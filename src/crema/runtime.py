"""The interpreter: deterministic cooperative scheduling on a virtual clock.

Tasks are Python generators that yield a delay in seconds. The scheduler owns
the clock, advances the machine in fixed steps between wakes, and resumes due
tasks in task-id order — so `parallel` blocks are concurrent in simulated time
but perfectly reproducible.
"""

from __future__ import annotations

import traceback
from datetime import datetime, timezone
from typing import Any, Generator

from .builtins_spec import OP_SPECS
from .errors import (
    AssertionFailure,
    BudgetExceeded,
    CremaError,
    MachineFault,
    RuntimeFault,
)
from .machine import MachineConfig, SimMachine
from .sema import check, const_eval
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
from .values import Quantity, fmt, type_of

TRACE_SCHEMA = "crema.trace/1"


class Env:
    def __init__(self, parent: "Env | None" = None):
        self.vars: dict[str, Any] = {}
        self.parent = parent

    def declare(self, name: str, value: Any) -> None:
        self.vars[name] = value

    def get(self, name: str, line: int | None = None) -> Any:
        env: Env | None = self
        while env is not None:
            if name in env.vars:
                return env.vars[name]
            env = env.parent
        raise RuntimeFault(f"unknown identifier '{name}'", line)

    def set(self, name: str, value: Any, line: int | None = None) -> None:
        env: Env | None = self
        while env is not None:
            if name in env.vars:
                env.vars[name] = value
                return
            env = env.parent
        raise RuntimeFault(f"'{name}' is not defined", line)


class ReturnSignal(Exception):
    pass


class Task:
    def __init__(self, tid: int, gen: Generator[float, None, Any], name: str, parent: int | None):
        self.tid = tid
        self.gen = gen
        self.name = name
        self.parent = parent
        self.wake = 0.0
        self.done = False
        self.result: Any = None


class Interp:
    def __init__(self, module: Module, machine: SimMachine, seed: int = 7, budget: float = 600.0):
        self.module = module
        self.machine = machine
        self.seed = seed
        self.budget = budget
        self.clock = 0.0
        self.tasks: dict[int, Task] = {}
        self.next_tid = 1
        self.globals = Env()
        self.steps: list[dict[str, Any]] = []
        self.log: list[dict[str, Any]] = []
        self.failure: dict[str, Any] | None = None
        self.status = "ok"
        self.recipe_name = ""
        self.params: dict[str, Any] = {}
        self.global_values: dict[str, Any] = {}
        self.parallel_depth = 0
        self.current_task = 0

    # -- public ----------------------------------------------------------
    def run(self, recipe_name: str | None, overrides: dict[str, Any] | None = None) -> dict[str, Any]:
        started = datetime.now(timezone.utc).isoformat(timespec="seconds")
        try:
            self._run(recipe_name, overrides or {})
        except CremaError as exc:
            self.status = {
                MachineFault: "fault",
                AssertionFailure: "assert_failed",
                BudgetExceeded: "budget_exceeded",
            }.get(type(exc), "error")
            if exc.line is None:
                open_steps = [s for s in self.steps if s["end"] is None]
                if open_steps:
                    exc.line = open_steps[-1]["line"]
            self.failure = exc.to_dict()
        except Exception as exc:  # pragma: no cover - defensive
            self.status = "error"
            self.failure = {
                "severity": "error",
                "code": "E900",
                "message": f"internal error: {type(exc).__name__}: {exc}",
                "line": None,
            }
            if __import__("os").environ.get("CREMA_DEBUG"):
                self.failure["traceback"] = traceback.format_exc()

        for task in self.tasks.values():
            task.done = True
        for step in self.steps:
            if step["end"] is None:
                step["end"] = round(self.clock, 2)
                step["status"] = "error"

        metrics = self.machine.metrics()
        metrics["program_s"] = round(self.clock, 2)

        trace = {
            "schema": TRACE_SCHEMA,
            "program": {
                "recipe": self.recipe_name,
                "machine": self.machine.cfg.name,
                "grinder": self.machine.cfg.grinder,
                "max_pressure": self.machine.cfg.max_pressure,
                "boiler_target_c": self.machine.boiler_target,
                "seed": self.seed,
            },
            "started_at": started,
            "status": self.status,
            "failure": self.failure,
            "duration_s": round(self.clock, 2),
            "recipe_params": {k: fmt(v) for k, v in self.params.items()},
            "steps": self._sorted_steps(),
            "log": self.log,
            "samples": self.machine.samples,
            "metrics": metrics,
        }
        return trace

    # -- setup -----------------------------------------------------------
    def _run(self, recipe_name: str | None, overrides: dict[str, Any]) -> None:
        recipe = self._select_recipe(recipe_name)
        for stmt in self.module.globals:
            value = self.eval(stmt.expr, self.globals)
            self.globals.declare(stmt.name, value)
            self.global_values[stmt.name] = value

        env = Env(self.globals)
        for param in recipe.params:
            if param.name in overrides:
                value = overrides[param.name]
                if isinstance(value, (int, float)) and not isinstance(value, bool):
                    value = Quantity(float(value))
            elif param.default is not None:
                value = const_eval(param.default, self.global_values)
            else:
                raise RuntimeFault(f"missing argument '{param.name}' for '{recipe.name}'")
            if param.default is not None:
                expected = type_of(const_eval(param.default, self.global_values))
                got = type_of(value)
                if got != expected:
                    raise RuntimeFault(
                        f"parameter '{param.name}' expects {expected}, got {got}"
                    )
            env.declare(param.name, value)
            self.params[param.name] = value

        self.recipe_name = recipe.name
        self._spawn(self.exec_recipe_body(recipe, env), f"recipe:{recipe.name}", None)
        self._loop()

    def _select_recipe(self, name: str | None) -> RecipeDecl:
        recipes = self.module.recipes
        if name:
            if name not in recipes:
                raise RuntimeFault(
                    f"unknown recipe '{name}' — available: {', '.join(recipes)}"
                )
            return recipes[name]
        if "main" in recipes:
            return recipes["main"]
        if len(recipes) == 1:
            return next(iter(recipes.values()))
        raise RuntimeFault(
            "program has several recipes; choose one of: " + ", ".join(recipes)
        )

    # -- scheduler -------------------------------------------------------
    def _spawn(self, gen: Generator[float, None, Any], name: str, parent: int | None) -> Task:
        if len(self.tasks) > 64:
            raise RuntimeFault("too many concurrent tasks")
        task = Task(self.next_tid, gen, name, parent)
        task.wake = self.clock
        self.tasks[task.tid] = task
        self.next_tid += 1
        return task

    def _loop(self) -> None:
        iterations = 0
        while True:
            iterations += 1
            if iterations > 2_000_000:
                raise RuntimeFault("scheduler exceeded its iteration guard")
            live = [t for t in self.tasks.values() if not t.done]
            if not live:
                return
            next_wake = min(t.wake for t in live)
            if next_wake > self.budget:
                raise BudgetExceeded(
                    f"program exceeded the {self.budget:.0f} s simulated-time budget"
                )
            if next_wake > self.clock + 1e-9:
                self.machine.advance_to(next_wake)
                self.clock = next_wake
            due = sorted((t for t in live if t.wake <= self.clock + 1e-9), key=lambda t: t.tid)
            if not due:
                raise RuntimeFault("scheduler stalled")
            for task in due:
                self.current_task = task.tid
                try:
                    delay = next(task.gen)
                except StopIteration as stop:
                    task.done = True
                    task.result = stop.value
                    continue
                if not isinstance(delay, (int, float)):
                    raise RuntimeFault(f"task '{task.name}' yielded a non-delay")
                task.wake = self.clock + max(0.02, float(delay))

    # -- execution -------------------------------------------------------
    def exec_recipe_body(
        self, recipe: RecipeDecl, env: Env
    ) -> Generator[float, None, dict[str, Any]]:
        start = self.clock
        try:
            yield from self.exec_block(recipe.body, env)
        except ReturnSignal:
            pass
        return {"ok": True, "time": Quantity(self.clock - start, "time")}

    def exec_block(self, stmts: list[Any], env: Env) -> Generator[float, None, None]:
        for stmt in stmts:
            yield from self.exec_stmt(stmt, env)

    def exec_stmt(self, stmt: Any, env: Env) -> Generator[float, None, None]:
        if isinstance(stmt, Let):
            if self.parallel_depth:
                raise RuntimeFault("`let` is not allowed inside `parallel`", stmt.line)
            if isinstance(stmt.expr, OpCall):
                value = yield from self.exec_op(stmt.expr, env)
            else:
                value = self.eval(stmt.expr, env)
            env.declare(stmt.name, value)
            return

        if isinstance(stmt, Assign):
            if self.parallel_depth:
                raise RuntimeFault("assignment is not allowed inside `parallel`", stmt.line)
            if isinstance(stmt.expr, OpCall):
                value = yield from self.exec_op(stmt.expr, env)
            else:
                value = self.eval(stmt.expr, env)
            env.set(stmt.name, value, stmt.line)
            return

        if isinstance(stmt, If):
            cond = self.eval(stmt.cond, env)
            if not isinstance(cond, bool):
                raise RuntimeFault("`if` condition is not a boolean", stmt.line)
            branch = stmt.body if cond else stmt.orelse
            yield from self.exec_block(branch, env)
            return

        if isinstance(stmt, Repeat):
            count = self.eval(stmt.count, env)
            n = int(count.require(None, "repeat count")) if isinstance(count, Quantity) else -1
            if n < 0 or n > 50:
                raise RuntimeFault("repeat count must be between 0 and 50", stmt.line)
            for _ in range(n):
                yield from self.exec_block(stmt.body, env)
            return

        if isinstance(stmt, While):
            guard = 0
            while True:
                cond = self.eval(stmt.cond, env)
                if not isinstance(cond, bool):
                    raise RuntimeFault("`while` condition is not a boolean", stmt.line)
                if not cond:
                    break
                guard += 1
                if guard > 200:
                    raise RuntimeFault("`while` loop exceeded 200 iterations", stmt.line)
                yield from self.exec_block(stmt.body, env)
            return

        if isinstance(stmt, Parallel):
            yield from self.exec_parallel(stmt, env)
            return

        if isinstance(stmt, Wait):
            duration = self.eval(stmt.duration, env)
            seconds = duration.require("time", "wait") if isinstance(duration, Quantity) else -1
            if seconds < 0 or seconds > 300:
                raise RuntimeFault("wait duration must be between 0 and 300 s", stmt.line)
            step = self._begin_step("wait", f"wait {fmt(duration)}", stmt.line)
            yield seconds
            self._end_step(step)
            return

        if isinstance(stmt, Log):
            value = self.eval(stmt.expr, env)
            self.log.append({"t": round(self.clock, 2), "level": "info", "message": fmt(value)})
            return

        if isinstance(stmt, Assert):
            cond = self.eval(stmt.cond, env)
            message = self.eval(stmt.message, env)
            if not isinstance(cond, bool):
                raise RuntimeFault("`assert` condition is not a boolean", stmt.line)
            if not cond:
                raise AssertionFailure(fmt(message), stmt.line)
            return

        if isinstance(stmt, Abort):
            message = self.eval(stmt.message, env)
            raise RuntimeFault(f"aborted: {fmt(message)}", stmt.line)

        if isinstance(stmt, Return):
            raise ReturnSignal()

        if isinstance(stmt, OpCall):
            yield from self.exec_op(stmt, env)
            return

        if isinstance(stmt, RecipeCall):
            yield from self.exec_call(stmt, env)
            return

        raise RuntimeFault(f"unsupported statement {type(stmt).__name__}", getattr(stmt, "line", None))

    def exec_parallel(self, stmt: Parallel, env: Env) -> Generator[float, None, None]:
        self.parallel_depth += 1
        try:
            children = []
            for sub in stmt.body:
                child = self._spawn(self.exec_stmt(sub, env), f"parallel:{self.current_task}", self.current_task)
                children.append(child)
        finally:
            self.parallel_depth -= 1
        step = self._begin_step("parallel", f"parallel ×{len(children)}", stmt.line)
        while any(not c.done for c in children):
            yield 0.05
        self._end_step(step)

    def exec_call(self, stmt: RecipeCall, env: Env) -> Generator[float, None, dict[str, Any] | None]:
        target = self.module.recipes.get(stmt.name)
        if target is None:
            raise RuntimeFault(f"unknown recipe '{stmt.name}'", stmt.line)
        call_env = Env(self.globals)
        args = [self.eval(a, env) for a in stmt.args]
        for idx, param in enumerate(target.params):
            if idx < len(args):
                call_env.declare(param.name, args[idx])
            elif param.default is not None:
                call_env.declare(param.name, const_eval(param.default, self.global_values))
            else:
                raise RuntimeFault(
                    f"'{stmt.name}' is missing argument '{param.name}'", stmt.line
                )
        step = self._begin_step("call", f"call {stmt.name}", stmt.line)
        result = yield from self.exec_recipe_body(target, call_env)
        self._end_step(step)
        return result

    # -- device ops ------------------------------------------------------
    def exec_op(self, stmt: OpCall, env: Env) -> Generator[float, None, dict[str, Any]]:
        spec = OP_SPECS[stmt.name]
        values: dict[str, Any] = {}
        for key, expr in stmt.args.items():
            value = self.eval(expr, env)
            if key.startswith("_"):
                idx = int(key[1:])
                arg_key = spec.args[idx].key or f"arg{idx}"
                values[arg_key] = value
            else:
                values[key] = value
        label = _op_label(stmt.name, spec, values)
        step = self._begin_step(stmt.name, label, stmt.line)
        handler = getattr(self, f"op_{stmt.name}", None)
        if handler is None:
            raise RuntimeFault(f"machine does not implement '{stmt.name}'", stmt.line)
        try:
            result = yield from handler(values)
        except MachineFault as exc:
            if exc.line is None:
                exc.line = stmt.line
            step["status"] = "error"
            self._end_step(step)
            raise
        except CremaError:
            step["status"] = "error"
            self._end_step(step)
            raise
        self._end_step(step)
        return result

    # -- op implementations ----------------------------------------------
    def op_ready(self, a: dict[str, Any]) -> Generator[float, None, dict[str, Any]]:
        tol = _q(a.get("within", Quantity(1.0, "temp")), "temp", "within")
        timeout = _q(a.get("timeout", Quantity(120.0, "time")), "time", "timeout")
        start = self.clock
        ok = False
        while True:
            if abs(self.machine.boiler - self.machine.boiler_target) <= tol:
                ok = True
                break
            if self.clock - start >= timeout:
                break
            yield 0.1
        return {
            "ok": ok,
            "time": Quantity(self.clock - start, "time"),
            "temp": Quantity(self.machine.boiler, "temp"),
        }

    def op_grind(self, a: dict[str, Any]) -> Generator[float, None, dict[str, Any]]:
        mass = _q(a["arg0"], "mass", "grind dose")
        step = _q(a["at"], None, "grind setting")
        if self.machine.basket_g > 0:
            raise MachineFault("basket is already loaded — extract or dump first")
        if self.machine.mode != "idle":
            raise MachineFault("cannot grind while the group is running")
        duration = max(2.0, 0.16 * mass * (1 + (20 - step) / 60))
        t0 = self.clock
        while self.clock - t0 < duration - 1e-9:
            yield min(0.05, duration - (self.clock - t0))
        info = self.machine.load_basket(mass, step)
        return {
            "dose": info["dose"],
            "step": Quantity(step),
            "time": Quantity(self.clock - t0, "time"),
            "fines": info["fines"],
        }

    def op_tamp(self, a: dict[str, Any]) -> Generator[float, None, dict[str, Any]]:
        force = _q(a["arg0"], "force", "tamp force")
        if self.machine.basket_g <= 0:
            raise MachineFault("nothing to tamp — grind first")
        if self.machine.mode != "idle":
            raise MachineFault("cannot tamp while the group is running")
        if force < 10:
            self.log.append(
                {"t": round(self.clock, 2), "level": "warn", "message": f"light tamp {force:.0f} N"}
            )
        t0 = self.clock
        yield 2.2
        self.machine.tamp(force)
        return {"force": Quantity(force, "force"), "time": Quantity(self.clock - t0, "time")}

    def op_preinfuse(self, a: dict[str, Any]) -> Generator[float, None, dict[str, Any]]:
        duration = _q(a["arg0"], "time", "preinfusion time")
        pressure = _q(a["at"], "pressure", "preinfusion pressure")
        start_cup = self.machine.begin_preinfuse(pressure)
        t0 = self.clock
        while self.clock - t0 < duration - 1e-9:
            yield min(0.02, duration - (self.clock - t0))
        self.machine.end_preinfuse()
        return {
            "time": Quantity(self.clock - t0, "time"),
            "pressure": Quantity(pressure, "pressure"),
            "yield": Quantity(max(0.0, self.machine.cup_g - start_cup), "mass"),
        }

    def op_extract(self, a: dict[str, Any]) -> Generator[float, None, dict[str, Any]]:
        pressure = _q(a["at"], "pressure", "extraction pressure")
        target = _q(a["to"], "mass", "target yield")
        timeout = _q(a["timeout"], "time", "extraction timeout")
        self.machine.begin_extract(pressure)
        start_cup = self.machine.shot_origin
        t0 = self.clock
        ok = False
        while True:
            if self.machine.cup_g >= start_cup + target - 1e-6:
                ok = True
                break
            if self.clock - t0 >= timeout:
                break
            yield 0.02
        shot = self.machine.end_extract(ok)
        return shot.to_record()

    def op_steam(self, a: dict[str, Any]) -> Generator[float, None, dict[str, Any]]:
        volume = _q(a["arg0"], "volume", "milk volume")
        target = _q(a["to"], "temp", "milk target")
        froth = _q(a.get("froth", Quantity(0.0)), None, "froth")
        if volume <= 0:
            raise RuntimeFault("steam volume must be positive")
        self.machine.begin_steam(volume, target, froth)
        t0 = self.clock
        guard = 180.0
        while self.machine.milk_c < target and self.clock - t0 < guard:
            yield 0.02
        result = self.machine.end_steam()
        return {
            "volume": Quantity(result.volume_ml, "volume"),
            "temp": Quantity(result.temp_c, "temp"),
            "time": Quantity(result.time_s, "time"),
            "foam": Quantity(result.foam),
        }

    def op_pour(self, a: dict[str, Any]) -> Generator[float, None, dict[str, Any]]:
        volume = _q(a["arg0"], "volume", "pour volume")
        source = a.get("of", "milk")
        if not isinstance(source, str):
            raise RuntimeFault("pour source must be 'milk' or 'water'")
        duration = max(0.3, volume / 45.0)
        t0 = self.clock
        while self.clock - t0 < duration - 1e-9:
            yield min(0.05, duration - (self.clock - t0))
        self.machine.pour(volume, source)
        return {"volume": Quantity(volume, "volume"), "time": Quantity(duration, "time")}

    def op_purge(self, a: dict[str, Any]) -> Generator[float, None, dict[str, Any]]:
        t0 = self.clock
        yield 2.0
        self.machine.purge()
        return {"time": Quantity(self.clock - t0, "time")}

    def op_serve(self, a: dict[str, Any]) -> Generator[float, None, dict[str, Any]]:
        label = a.get("arg0", "")
        if label and not isinstance(label, str):
            raise RuntimeFault("serve label must be text")
        t0 = self.clock
        yield 0.4
        self.machine.serve()
        if label:
            self.log.append(
                {"t": round(self.clock, 2), "level": "info", "message": f"served: {label}"}
            )
        return {"time": Quantity(self.clock - t0, "time")}

    # -- expressions -----------------------------------------------------
    def eval(self, expr: Any, env: Env) -> Any:
        if isinstance(expr, OpCall):
            raise RuntimeFault(
                "a machine operation can only be captured directly: "
                "`let shot = extract ...`",
                expr.line,
            )
        if isinstance(expr, Literal):
            return expr.value

        if isinstance(expr, Var):
            return env.get(expr.name, expr.line)

        if isinstance(expr, Field):
            base = self.eval(expr.base, env)
            if not isinstance(base, dict):
                raise RuntimeFault(f"'{expr.name}' is not a record field", expr.line)
            if expr.name not in base:
                raise RuntimeFault(f"record has no field '{expr.name}'", expr.line)
            return base[expr.name]

        if isinstance(expr, Unary):
            value = self.eval(expr.operand, env)
            if expr.op == "not":
                if not isinstance(value, bool):
                    raise RuntimeFault("`not` needs a boolean", expr.line)
                return not value
            if not isinstance(value, Quantity):
                raise RuntimeFault("cannot negate a non-number", expr.line)
            return -value

        if isinstance(expr, Binary):
            if expr.op == "and":
                left = self.eval(expr.left, env)
                if left is False:
                    return False
                if not isinstance(left, bool):
                    raise RuntimeFault("`and` needs booleans", expr.line)
                right = self.eval(expr.right, env)
                if not isinstance(right, bool):
                    raise RuntimeFault("`and` needs booleans", expr.line)
                return left and right
            if expr.op == "or":
                left = self.eval(expr.left, env)
                if left is True:
                    return True
                if not isinstance(left, bool):
                    raise RuntimeFault("`or` needs booleans", expr.line)
                right = self.eval(expr.right, env)
                if not isinstance(right, bool):
                    raise RuntimeFault("`or` needs booleans", expr.line)
                return left or right

            left = self.eval(expr.left, env)
            right = self.eval(expr.right, env)
            try:
                return _apply(expr.op, left, right)
            except CremaError as exc:
                if exc.line is None:
                    exc.line = expr.line
                raise

        if isinstance(expr, BuiltinCall):
            return self._call_builtin(expr, env)

        raise RuntimeFault(
            f"unsupported expression {type(expr).__name__}", getattr(expr, "line", None)
        )

    def _call_builtin(self, call: BuiltinCall, env: Env) -> Any:
        name = call.name
        args = [self.eval(a, env) for a in call.args]
        if name == "now":
            return Quantity(self.clock, "time")
        if name in ("min", "max", "clamp", "abs", "round"):
            mapped = [
                Quantity(float(a)) if isinstance(a, (int, float)) and not isinstance(a, bool) else a
                for a in args
            ]
            for a in mapped:
                if not isinstance(a, Quantity):
                    raise RuntimeFault(f"{name}() needs numbers", call.line)
            if name == "abs":
                _arity(name, mapped, 1, call.line)
                return Quantity(abs(mapped[0].mag), mapped[0].unit)
            if name == "round":
                _arity(name, mapped, 1, call.line)
                return Quantity(round(mapped[0].mag), mapped[0].unit)
            if name in ("min", "max"):
                _arity(name, mapped, 2, call.line)
                pick = min if name == "min" else max
                return pick(mapped[0], mapped[1])
            _arity(name, mapped, 3, call.line)
            lo, hi = mapped[1], mapped[2]
            if lo > hi:
                lo, hi = hi, lo
            return min(max(mapped[0], lo), hi)
        raise RuntimeFault(f"unknown function '{name}()'", call.line)

    # -- trace helpers ---------------------------------------------------
    def _begin_step(self, op: str, label: str, line: int | None) -> dict[str, Any]:
        step = {
            "id": len(self.steps) + 1,
            "task": self.current_task,
            "op": op,
            "label": label,
            "line": line,
            "start": round(self.clock, 2),
            "end": None,
            "status": "ok",
        }
        self.steps.append(step)
        return step

    def _end_step(self, step: dict[str, Any]) -> None:
        step["end"] = round(self.clock, 2)

    def _sorted_steps(self) -> list[dict[str, Any]]:
        return sorted(
            self.steps,
            key=lambda s: (s["start"], s["task"], s["id"]),
        )


def _apply(op: str, left: Any, right: Any) -> Any:
    if isinstance(left, bool) or isinstance(right, bool):
        if op == "==":
            return left == right
        if op == "!=":
            return left != right
        raise RuntimeFault(f"`{op}` does not work on booleans")
    if isinstance(left, str) or isinstance(right, str):
        if op == "==":
            return left == right
        if op == "!=":
            return left != right
        raise RuntimeFault(f"`{op}` does not work on text")
    if not isinstance(left, Quantity) or not isinstance(right, Quantity):
        raise RuntimeFault("expected numbers")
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
    raise RuntimeFault(f"unknown operator '{op}'")


def _q(value: Any, dim: str | None, where: str) -> float:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        value = Quantity(float(value))
    if not isinstance(value, Quantity):
        raise RuntimeFault(f"{where} must be a number")
    return value.require(dim, where)


def _arity(name: str, args: list[Any], n: int, line: int) -> None:
    if len(args) != n:
        raise RuntimeFault(f"{name}() takes {n} argument(s)", line)


def _op_label(name: str, spec: Any, values: dict[str, Any]) -> str:
    parts = [name]
    for key, value in values.items():
        if key.startswith("arg"):
            parts.append(fmt(value))
        else:
            parts.append(f"{key} {fmt(value)}")
    return " ".join(parts)


def run_trace(
    module: Module,
    recipe: str | None = None,
    params: dict[str, Any] | None = None,
    seed: int = 7,
    budget: float = 600.0,
) -> dict[str, Any]:
    cfg = MachineConfig.from_decl(module.machine())
    machine = SimMachine(cfg, seed=seed)
    interp = Interp(module, machine, seed=seed, budget=budget)
    return interp.run(recipe, params)
