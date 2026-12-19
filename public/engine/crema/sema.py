"""Static analysis: names, units, arity, safety and barista-specific smells.

The checker never stops at the first problem — it collects diagnostics so the
IDE and CLI can show everything wrong with a recipe in one pass.
"""

from __future__ import annotations

from typing import Any

from .builtins_spec import (
    MACHINE_KEYS,
    OP_SPECS,
    RECIPE_RECORD,
    RECORD_FIELDS,
    SAFE_BOILER_TARGET_MAX_C,
    SAFE_MILK_MAX_C,
    SAFE_PRESSURE_MAX_BAR,
)
from .errors import Diagnostic, UnitError
from .syntax import (
    Abort,
    Assert,
    Assign,
    Binary,
    BuiltinCall,
    Field,
    If,
    Let,
    Literal,
    Log,
    Module,
    OpCall,
    Parallel,
    RecipeCall,
    RecipeDecl,
    Repeat,
    Return,
    Unary,
    Var,
    Wait,
    While,
)
from .values import DIMENSIONS, Quantity, SYMBOL, add_units, div_units, mul_units

NUMERIC = set(DIMENSIONS) | {"scalar"}  # includes 'scalar'


class TypeIssue(Exception):
    def __init__(self, message: str, line: int | None = None):
        super().__init__(message)
        self.message = message
        self.line = line


def type_of_value(value: Any) -> str:
    if isinstance(value, Quantity):
        return value.unit or "scalar"
    if isinstance(value, bool):
        return "bool"
    if isinstance(value, str):
        return "string"
    raise TypeIssue(f"unsupported literal {value!r}")


def record_fields(record_type: str) -> dict[str, str] | None:
    if not record_type.startswith("rec:"):
        return None
    name = record_type[4:]
    if name == "__recipe":
        return RECIPE_RECORD
    return RECORD_FIELDS.get(name)


def is_numeric(t: str) -> bool:
    return t in NUMERIC


class Checker:
    def __init__(self, module: Module):
        self.module = module
        self.diags: list[Diagnostic] = []
        self.globals: dict[str, str] = {}
        self.global_values: dict[str, Any] = {}
        self.machine_cfg: dict[str, Any] = {}

    # -- entry -----------------------------------------------------------
    def run(self) -> list[Diagnostic]:
        for stmt in self.module.globals:
            self.check_global(stmt)
        self.check_machine()
        for recipe in self.module.recipes.values():
            self.check_recipe(recipe)
        self.diags.sort(key=lambda d: (d.line or 0, d.severity != "error"))
        return self.diags

    def error(self, code: str, message: str, line: int | None) -> None:
        self.diags.append(Diagnostic("error", code, message, line))

    def warn(self, code: str, message: str, line: int | None) -> None:
        self.diags.append(Diagnostic("warning", code, message, line))

    # -- machine ---------------------------------------------------------
    def check_machine(self) -> None:
        decl = self.module.machine()
        if decl is None:
            return
        seen: dict[str, Any] = {}
        for key, expr in decl.entries.items():
            if key not in MACHINE_KEYS:
                self.error(
                    "E120",
                    f"unknown machine setting '{key}' (allowed: {', '.join(MACHINE_KEYS)})",
                    expr.line,
                )
                continue
            want = MACHINE_KEYS[key]
            try:
                value = const_eval(expr, {})
            except TypeIssue as exc:
                self.error("E121", exc.message, exc.line or expr.line)
                continue
            got = type_of_value(value)
            if got != want:
                self.error(
                    "E122",
                    f"machine '{key}' expects {SYMBOL.get(want, want)}, got "
                    f"{SYMBOL.get(got, got)}",
                    expr.line,
                )
                continue
            seen[key] = value
        self.machine_cfg = seen
        boiler = seen.get("boiler")
        if boiler is not None and boiler.mag > SAFE_BOILER_TARGET_MAX_C:
            self.error(
                "E123",
                f"boiler target {boiler.mag:.0f} °C exceeds the safe maximum "
                f"{SAFE_BOILER_TARGET_MAX_C:.0f} °C",
                decl.line,
            )
        pressure = seen.get("max_pressure")
        if pressure is not None and pressure.mag > SAFE_PRESSURE_MAX_BAR:
            self.error(
                "E124",
                f"max_pressure {pressure.mag:.1f} bar exceeds machine limit "
                f"{SAFE_PRESSURE_MAX_BAR:.0f} bar",
                decl.line,
            )
        for key in ("boiler", "ambient", "max_pressure"):
            if key in seen and seen[key].mag <= 0:
                self.error("E125", f"machine '{key}' must be positive", decl.line)

    # -- globals ---------------------------------------------------------
    def check_global(self, stmt: Let) -> None:
        try:
            t = self.infer(stmt.expr, self.globals)
        except TypeIssue as exc:
            self.error("E102", exc.message, exc.line or stmt.line)
            t = "scalar"
        if stmt.name in self.globals:
            self.error("E103", f"duplicate global '{stmt.name}'", stmt.line)
        self.globals[stmt.name] = t
        try:
            self.global_values[stmt.name] = const_eval(stmt.expr, self.global_values)
        except TypeIssue:
            pass  # runtime-evaluated global; fine, just not foldable

    # -- recipes ---------------------------------------------------------
    def check_recipe(self, recipe: RecipeDecl) -> None:
        env = dict(self.globals)
        seen_params: set[str] = set()
        default_seen = False
        for param in recipe.params:
            if param.name in seen_params:
                self.error("E104", f"duplicate parameter '{param.name}'", param.line)
            seen_params.add(param.name)
            if param.default is None:
                if default_seen:
                    self.error(
                        "E105",
                        f"required parameter '{param.name}' must come before optional ones",
                        param.line,
                    )
                env[param.name] = "scalar"
            else:
                default_seen = True
                try:
                    value = const_eval(param.default, self.global_values)
                    env[param.name] = type_of_value(value)
                except TypeIssue as exc:
                    self.error("E106", exc.message, exc.line or param.line)
                    env[param.name] = "scalar"

        self.op_trail: list[tuple[str, OpCall]] = []
        self.in_parallel = 0
        self.check_block(recipe.body, env)
        self.recipe_warnings(recipe)

    def check_block(self, stmts: list[Any], env: dict[str, str]) -> None:
        for stmt in stmts:
            try:
                self.check_stmt(stmt, env)
            except TypeIssue as exc:
                self.error("E110", exc.message, exc.line or getattr(stmt, "line", None))

    def check_stmt(self, stmt: Any, env: dict[str, str]) -> None:
        if isinstance(stmt, Let):
            if self.in_parallel:
                raise TypeIssue("`let` is not allowed inside `parallel`", stmt.line)
            if isinstance(stmt.expr, OpCall):
                self.check_op(stmt.expr, env)
                t = f"rec:{stmt.expr.name}"
            else:
                t = self.infer(stmt.expr, env)
            if stmt.name in env:
                self.error("E111", f"'{stmt.name}' is already defined", stmt.line)
            env[stmt.name] = t
            return

        if isinstance(stmt, Assign):
            if self.in_parallel:
                raise TypeIssue("assignment is not allowed inside `parallel`", stmt.line)
            if stmt.name not in env:
                raise TypeIssue(f"'{stmt.name}' is not defined", stmt.line)
            if isinstance(stmt.expr, OpCall):
                self.check_op(stmt.expr, env)
                t = f"rec:{stmt.expr.name}"
            else:
                t = self.infer(stmt.expr, env)
            if t != env[stmt.name]:
                raise TypeIssue(
                    f"'{stmt.name}' is {env[stmt.name]}, cannot assign {t}", stmt.line
                )
            return

        if isinstance(stmt, If):
            cond = self.infer(stmt.cond, env)
            if cond != "bool":
                raise TypeIssue(f"`if` needs a condition, got {cond}", stmt.line)
            self.check_block(stmt.body, env)
            self.check_block(stmt.orelse, env)
            return

        if isinstance(stmt, Repeat):
            n = self.infer(stmt.count, env)
            if n != "scalar":
                raise TypeIssue(f"`repeat` needs a count, got {n}", stmt.line)
            self.check_block(stmt.body, env)
            return

        if isinstance(stmt, While):
            cond = self.infer(stmt.cond, env)
            if cond != "bool":
                raise TypeIssue(f"`while` needs a condition, got {cond}", stmt.line)
            self.check_block(stmt.body, env)
            return

        if isinstance(stmt, Parallel):
            self.in_parallel += 1
            try:
                self.check_block(stmt.body, env)
            finally:
                self.in_parallel -= 1
            return

        if isinstance(stmt, Wait):
            t = self.infer(stmt.duration, env)
            if t != "time":
                raise TypeIssue(f"`wait` needs a time, got {t}", stmt.line)
            self.op_trail.append(("wait", stmt))  # type: ignore[arg-type]
            return

        if isinstance(stmt, Log):
            self.infer(stmt.expr, env)
            return

        if isinstance(stmt, Assert):
            cond = self.infer(stmt.cond, env)
            msg = self.infer(stmt.message, env)
            if cond != "bool":
                raise TypeIssue(f"`assert` needs a condition, got {cond}", stmt.line)
            if msg != "string":
                raise TypeIssue(f"`assert` message must be text, got {msg}", stmt.line)
            return

        if isinstance(stmt, Abort):
            msg = self.infer(stmt.message, env)
            if msg != "string":
                raise TypeIssue(f"`abort` message must be text, got {msg}", stmt.line)
            return

        if isinstance(stmt, Return):
            if stmt.expr is not None:
                raise TypeIssue("recipes do not return values; use an op record", stmt.line)
            if self.in_parallel:
                raise TypeIssue("`return` is not allowed inside `parallel`", stmt.line)
            return

        if isinstance(stmt, OpCall):
            self.check_op(stmt, env)
            return

        if isinstance(stmt, RecipeCall):
            self.check_recipe_call(stmt, env)
            return

        raise TypeIssue(f"unsupported statement {type(stmt).__name__}", getattr(stmt, "line", None))

    # -- ops -------------------------------------------------------------
    def check_op(self, call: OpCall, env: dict[str, str]) -> None:
        spec = OP_SPECS[call.name]
        positional = 0
        for key, expr in call.args.items():
            if key.startswith("_"):
                arg_spec = spec.args[positional]
                positional += 1
            else:
                arg_spec = next(a for a in spec.args if a.key == key)
            actual = self.infer(expr, env)
            self.expect_dim(actual, arg_spec.dim, f"`{call.name} {arg_spec.key or 'value'}`", expr.line)

        provided = {
            (spec.args[int(k[1:])].key if k.startswith("_") else k): v
            for k, v in call.args.items()
        }
        for arg in spec.args:
            if arg.required and arg.key not in provided:
                # positional required args are stored under _N; handled above
                idx = spec.args.index(arg)
                if f"_{idx}" not in call.args:
                    raise TypeIssue(f"`{call.name}` is missing `{arg.key}`", call.line)
        self.op_trail.append((call.name, call))

    def expect_dim(self, actual: str, want: str, where: str, line: int) -> None:
        if actual != want:
            want_label = f"{want} ({SYMBOL[want]})" if want in SYMBOL else want
            got_label = f"{actual} ({SYMBOL[actual]})" if actual in SYMBOL else actual
            self.error(
                "E112",
                f"{where} expects {want_label}, got {got_label}",
                line,
            )

    def check_recipe_call(self, call: RecipeCall, env: dict[str, str]) -> None:
        target = self.module.recipes.get(call.name)
        if target is None:
            raise TypeIssue(f"unknown recipe '{call.name}'", call.line)
        if len(call.args) > len(target.params):
            raise TypeIssue(
                f"'{call.name}' takes {len(target.params)} argument(s), got {len(call.args)}",
                call.line,
            )
        for idx, expr in enumerate(call.args):
            actual = self.infer(expr, env)
            param = target.params[idx]
            expected = "scalar"
            if param.default is not None:
                try:
                    expected = type_of_value(const_eval(param.default, self.global_values))
                except TypeIssue:
                    pass
            if actual != expected:
                self.error(
                    "E113",
                    f"argument {idx + 1} of '{call.name}' expects "
                    f"{SYMBOL.get(expected, expected)}, got {SYMBOL.get(actual, actual)}",
                    expr.line,
                )
        for param in target.params[len(call.args) :]:
            if param.default is None:
                raise TypeIssue(f"'{call.name}' is missing argument '{param.name}'", call.line)

    # -- expressions -----------------------------------------------------
    def infer(self, expr: Any, env: dict[str, str]) -> str:
        if isinstance(expr, OpCall):
            raise TypeIssue(
                "a machine operation can only be captured directly: "
                "`let shot = extract ...`",
                expr.line,
            )
        if isinstance(expr, Literal):
            return type_of_value(expr.value)

        if isinstance(expr, Var):
            if expr.name not in env:
                raise TypeIssue(f"unknown identifier '{expr.name}'", expr.line)
            return env[expr.name]

        if isinstance(expr, Field):
            base = self.infer(expr.base, env)
            fields = record_fields(base)
            if fields is None:
                raise TypeIssue(f"{base} has no fields", expr.line)
            if expr.name not in fields:
                raise TypeIssue(
                    f"{base[4:]} has no field '{expr.name}' — available: "
                    f"{', '.join(fields)}",
                    expr.line,
                )
            return fields[expr.name]

        if isinstance(expr, Unary):
            if expr.op == "not":
                t = self.infer(expr.operand, env)
                if t != "bool":
                    raise TypeIssue(f"`not` needs a boolean, got {t}", expr.line)
                return "bool"
            t = self.infer(expr.operand, env)
            if not is_numeric(t):
                raise TypeIssue(f"cannot negate {t}", expr.line)
            return t

        if isinstance(expr, Binary):
            if expr.op in ("and", "or"):
                lt = self.infer(expr.left, env)
                rt = self.infer(expr.right, env)
                if lt != "bool" or rt != "bool":
                    raise TypeIssue(f"`{expr.op}` needs booleans", expr.line)
                return "bool"
            lt = self.infer(expr.left, env)
            rt = self.infer(expr.right, env)
            if expr.op in ("==", "!="):
                if lt != rt:
                    raise TypeIssue(f"cannot compare {lt} with {rt}", expr.line)
                return "bool"
            if expr.op in ("<", "<=", ">", ">="):
                if lt != rt or not is_numeric(lt):
                    raise TypeIssue(f"cannot compare {lt} with {rt}", expr.line)
                return "bool"
            if not is_numeric(lt) or not is_numeric(rt):
                raise TypeIssue(f"`{expr.op}` needs numbers", expr.line)
            try:
                lu = None if lt == "scalar" else lt
                ru = None if rt == "scalar" else rt
                if expr.op == "+":
                    return add_units(lu, ru) or "scalar"
                if expr.op == "-":
                    return add_units(lu, ru) or "scalar"
                if expr.op == "*":
                    return mul_units(lu, ru) or "scalar"
                if expr.op == "/":
                    return div_units(lu, ru) or "scalar"
                if expr.op == "%":
                    return add_units(lu, ru) or "scalar"
            except UnitError as exc:
                raise TypeIssue(exc.message, expr.line) from None
            raise TypeIssue(f"unknown operator '{expr.op}'", expr.line)

        if isinstance(expr, BuiltinCall):
            return self.infer_builtin(expr, env)

        raise TypeIssue(
            f"unsupported expression {type(expr).__name__}", getattr(expr, "line", None)
        )

    def infer_builtin(self, call: BuiltinCall, env: dict[str, str]) -> str:
        name = call.name
        types = [self.infer(a, env) for a in call.args]
        if name == "now":
            if types:
                raise TypeIssue("now() takes no arguments", call.line)
            return "time"
        if name in ("abs", "round"):
            if len(types) != 1 or not is_numeric(types[0]):
                raise TypeIssue(f"{name}() takes one number", call.line)
            return types[0]
        if name in ("min", "max"):
            if len(types) != 2 or not all(is_numeric(t) for t in types):
                raise TypeIssue(f"{name}() takes two numbers", call.line)
            if types[0] != types[1]:
                raise TypeIssue(f"{name}() arguments must match in unit", call.line)
            return types[0]
        if name == "clamp":
            if len(types) != 3 or not all(is_numeric(t) for t in types):
                raise TypeIssue("clamp() takes three numbers", call.line)
            if not (types[0] == types[1] == types[2]):
                raise TypeIssue("clamp() arguments must match in unit", call.line)
            return types[0]
        raise TypeIssue(f"unknown function '{name}()'", call.line)

    # -- domain warnings -------------------------------------------------
    def recipe_warnings(self, recipe: RecipeDecl) -> None:
        tamped = False
        preheated = False
        for name, call in self.op_trail:
            if name == "ready":
                preheated = True
            elif name == "grind":
                tamped = False
            elif name == "tamp":
                tamped = True
            elif name == "extract":
                if not tamped:
                    self.warn(
                        "W101",
                        "extracting without a tamp in this recipe — the puck will channel",
                        call.line,
                    )
                if not preheated:
                    self.warn(
                        "W105",
                        "extracting before `ready` — brew temperature may be low",
                        call.line,
                    )
        for name, call in self.op_trail:
            if name == "steam":
                expr = call.args.get("to")
                if expr is not None:
                    try:
                        value = const_eval(expr, self.global_values)
                        if isinstance(value, Quantity) and value.unit == "temp":
                            if value.mag > SAFE_MILK_MAX_C:
                                self.error(
                                    "E114",
                                    f"steaming to {value.mag:.0f} °C would scald the milk "
                                    f"(hard limit {SAFE_MILK_MAX_C:.0f} °C)",
                                    call.line,
                                )
                            elif value.mag > 70:
                                self.warn(
                                    "W102",
                                    f"steaming to {value.mag:.0f} °C scalds the milk "
                                    f"(target ≤ 68 °C)",
                                    call.line,
                                )
                    except TypeIssue:
                        pass
            if name == "extract":
                timeout = call.args.get("timeout")
                if timeout is not None:
                    try:
                        value = const_eval(timeout, self.global_values)
                        if isinstance(value, Quantity) and value.unit == "time" and value.mag > 60:
                            self.warn(
                                "W103",
                                "extraction timeout above 60 s — check the grind",
                                call.line,
                            )
                    except TypeIssue:
                        pass
            if name == "grind":
                step_expr = call.args.get("at")
                if step_expr is not None:
                    try:
                        value = const_eval(step_expr, self.global_values)
                        if isinstance(value, Quantity) and value.unit is None:
                            if not 1 <= value.mag <= 40:
                                self.warn(
                                    "W104",
                                    f"grind setting {value.mag:g} is outside 1–40",
                                    call.line,
                                )
                    except TypeIssue:
                        pass


# ---------------------------------------------------------------------------
# Constant folding (also used by the checker for machine settings and defaults)
# ---------------------------------------------------------------------------


def const_eval(expr: Any, env: dict[str, str] | None = None) -> Any:
    if isinstance(expr, Literal):
        return expr.value
    if isinstance(expr, Unary):
        value = const_eval(expr.operand, env)
        if expr.op == "not":
            if not isinstance(value, bool):
                raise TypeIssue("`not` needs a boolean", expr.line)
            return not value
        if not isinstance(value, Quantity):
            raise TypeIssue("cannot negate this value", expr.line)
        return -value
    if isinstance(expr, Binary):
        left = const_eval(expr.left, env)
        right = const_eval(expr.right, env)
        try:
            return _apply_binary(expr.op, left, right, expr.line)
        except (UnitError, ZeroDivisionError) as exc:
            raise TypeIssue(getattr(exc, "message", str(exc)), expr.line) from None
    if isinstance(expr, BuiltinCall):
        name = expr.name
        args = [const_eval(a, env) for a in expr.args]
        if name == "now":
            raise TypeIssue("now() is not constant", expr.line)
        if name in ("abs", "round"):
            _arity(name, args, 1, expr.line)
            if not isinstance(args[0], Quantity):
                raise TypeIssue(f"{name}() needs a number", expr.line)
            if name == "abs":
                return Quantity(abs(args[0].mag), args[0].unit)
            step = 1.0
            return Quantity(round(args[0].mag / step) * step, args[0].unit)
        if name in ("min", "max"):
            _arity(name, args, 2, expr.line)
            for a in args:
                if not isinstance(a, Quantity):
                    raise TypeIssue(f"{name}() needs numbers", expr.line)
            if args[0].unit != args[1].unit:
                raise TypeIssue(f"{name}() arguments must match in unit", expr.line)
            pick = min if name == "min" else max
            return pick(args[0], args[1])
        if name == "clamp":
            _arity(name, args, 3, expr.line)
            for a in args:
                if not isinstance(a, Quantity):
                    raise TypeIssue("clamp() needs numbers", expr.line)
            if not (args[0].unit == args[1].unit == args[2].unit):
                raise TypeIssue("clamp() arguments must match in unit", expr.line)
            lo, hi = args[1], args[2]
            if lo > hi:
                lo, hi = hi, lo
            return min(max(args[0], lo), hi)
        raise TypeIssue(f"unknown function '{name}()'", expr.line)
    if isinstance(expr, Var):
        if env and expr.name in env:
            return env[expr.name]
        raise TypeIssue(f"'{expr.name}' is not constant", expr.line)
    raise TypeIssue("expression is not constant", getattr(expr, "line", None))


def _arity(name: str, args: list[Any], n: int, line: int) -> None:
    if len(args) != n:
        raise TypeIssue(f"{name}() takes {n} argument(s)", line)


def _apply_binary(op: str, left: Any, right: Any, line: int) -> Any:
    if isinstance(left, bool) or isinstance(right, bool):
        if op in ("and", "or"):
            if not (isinstance(left, bool) and isinstance(right, bool)):
                raise TypeIssue(f"`{op}` needs booleans", line)
            return (left and right) if op == "and" else (left or right)
        if op in ("==", "!="):
            return (left == right) if op == "==" else (left != right)
        raise TypeIssue(f"`{op}` does not work on booleans", line)
    if isinstance(left, str) or isinstance(right, str):
        if op in ("==", "!=") and isinstance(left, str) and isinstance(right, str):
            return (left == right) if op == "==" else (left != right)
        raise TypeIssue(f"`{op}` does not work on text", line)
    if not isinstance(left, Quantity) or not isinstance(right, Quantity):
        raise TypeIssue("expected numbers", line)
    if op == "+":
        return left + right
    if op == "-":
        return left - right
    if op == "*":
        return left * right
    if op == "/":
        return left / right
    if op == "%":
        return left % right
    if op == "==":
        return left == right
    if op == "!=":
        return left != right
    if op == "<":
        return left < right
    if op == "<=":
        return left <= right
    if op == ">":
        return left > right
    if op == ">=":
        return left >= right
    raise TypeIssue(f"unknown operator '{op}'", line)


def check(module: Module) -> list[Diagnostic]:
    return Checker(module).run()
