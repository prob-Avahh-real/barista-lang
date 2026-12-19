"""Lexer, AST and recursive-descent parser for Crema.

The grammar is deliberately small and barista-shaped:

    recipe latte(dose = 18g) {
      grind dose at 12
      tamp 12N
      extract at 9bar to dose * 2 timeout 40s
    }

Newlines separate statements. Newlines inside parentheses are insignificant;
a trailing operator also continues a line.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .builtins_spec import OP_SPECS, ArgSpec
from .errors import LexError, ParseError
from .values import UNITS, Quantity

KEYWORDS = {
    "recipe",
    "machine",
    "let",
    "if",
    "else",
    "repeat",
    "while",
    "parallel",
    "wait",
    "log",
    "assert",
    "abort",
    "return",
    "call",
    "true",
    "false",
    "and",
    "or",
    "not",
}

TWO_CHAR_OPS = {"==", "!=", "<=", ">="}
ONE_CHAR_OPS = set("=+-*/%<>.,:(){};")


@dataclass
class Token:
    kind: str  # NUM STR IDENT KW OP NL EOF
    value: Any
    line: int
    col: int
    text: str = ""

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"Token({self.kind},{self.value!r},L{self.line})"


# ---------------------------------------------------------------------------
# Lexer
# ---------------------------------------------------------------------------


class Lexer:
    def __init__(self, source: str):
        self.src = source
        self.n = len(source)
        self.i = 0
        self.line = 1
        self.col = 1
        self.paren_depth = 0
        self.tokens: list[Token] = []

    def _emit(self, kind: str, value: Any, line: int, col: int, text: str = "") -> None:
        self.tokens.append(Token(kind, value, line, col, text))

    def _advance(self, k: int = 1) -> None:
        for _ in range(k):
            if self.i < self.n:
                if self.src[self.i] == "\n":
                    self.line += 1
                    self.col = 1
                else:
                    self.col += 1
                self.i += 1

    def tokenize(self) -> list[Token]:
        s = self.src
        while self.i < self.n:
            c = s[self.i]
            line, col = self.line, self.col

            if c in " \t\r":
                self._advance()
                continue

            if c == "\n":
                self._advance()
                if self.paren_depth == 0 and (not self.tokens or self.tokens[-1].kind != "NL"):
                    self._emit("NL", "\n", line, col)
                continue

            if c == "#":
                while self.i < self.n and s[self.i] != "\n":
                    self._advance()
                continue

            if c == '"':
                self._emit("STR", self._string(), line, col)
                continue

            if c.isdigit() or (c == "." and self.i + 1 < self.n and s[self.i + 1].isdigit()):
                self._emit("NUM", self._number(), line, col)
                continue

            if c.isalpha() or c == "_":
                word = self._ident()
                kind = "KW" if word in KEYWORDS else "IDENT"
                self._emit(kind, word, line, col, word)
                continue

            pair = s[self.i : self.i + 2]
            if pair in TWO_CHAR_OPS:
                self._emit("OP", pair, line, col, pair)
                self._advance(2)
                continue
            if c in ONE_CHAR_OPS:
                self._emit("OP", c, line, col, c)
                if c == "(":
                    self.paren_depth += 1
                elif c == ")":
                    self.paren_depth = max(0, self.paren_depth - 1)
                self._advance()
                continue

            raise LexError(f"unexpected character {c!r}", line)

        if self.tokens and self.tokens[-1].kind != "NL":
            self._emit("NL", "\n", self.line, self.col)
        self._emit("EOF", "", self.line, self.col)
        return self.tokens

    def _string(self) -> str:
        start_line = self.line
        self._advance()  # opening quote
        out: list[str] = []
        while self.i < self.n:
            c = self.src[self.i]
            if c == '"':
                self._advance()
                return "".join(out)
            if c == "\\":
                self._advance()
                if self.i >= self.n:
                    break
                esc = self.src[self.i]
                out.append({"n": "\n", "t": "\t", '"': '"', "\\": "\\"}.get(esc, esc))
                self._advance()
                continue
            if c == "\n":
                raise LexError("unterminated string literal", start_line)
            out.append(c)
            self._advance()
        raise LexError("unterminated string literal", start_line)

    def _number(self) -> Quantity:
        start = self.i
        while self.i < self.n and self.src[self.i].isdigit():
            self._advance()
        if self.i < self.n and self.src[self.i] == ".":
            self._advance()
            while self.i < self.n and self.src[self.i].isdigit():
                self._advance()
        raw = self.src[start : self.i]
        unit_start = self.i
        while self.i < self.n and self.src[self.i].isalpha():
            self._advance()
        unit = self.src[unit_start : self.i]
        amount = float(raw)
        if not unit:
            return Quantity(amount)
        if unit not in UNITS:
            raise LexError(f"unknown unit '{unit}'", self.line)
        factor, dim = UNITS[unit]
        return Quantity(amount * factor, dim)

    def _ident(self) -> str:
        start = self.i
        while self.i < self.n and (self.src[self.i].isalnum() or self.src[self.i] == "_"):
            self._advance()
        return self.src[start : self.i]


# ---------------------------------------------------------------------------
# AST
# ---------------------------------------------------------------------------


@dataclass
class Literal:
    value: Any
    line: int


@dataclass
class Var:
    name: str
    line: int


@dataclass
class Field:
    base: Any
    name: str
    line: int


@dataclass
class Unary:
    op: str
    operand: Any
    line: int


@dataclass
class Binary:
    op: str
    left: Any
    right: Any
    line: int


@dataclass
class BuiltinCall:
    name: str
    args: list[Any]
    line: int


# -- statements -------------------------------------------------------------


@dataclass
class Let:
    name: str
    expr: Any
    line: int


@dataclass
class Assign:
    name: str
    expr: Any
    line: int


@dataclass
class If:
    cond: Any
    body: list[Any]
    orelse: list[Any]
    line: int


@dataclass
class Repeat:
    count: Any
    body: list[Any]
    line: int


@dataclass
class While:
    cond: Any
    body: list[Any]
    line: int


@dataclass
class Parallel:
    body: list[Any]
    line: int


@dataclass
class Wait:
    duration: Any
    line: int


@dataclass
class Log:
    expr: Any
    line: int


@dataclass
class Assert:
    cond: Any
    message: Any
    line: int


@dataclass
class Abort:
    message: Any
    line: int


@dataclass
class Return:
    expr: Any
    line: int


@dataclass
class OpCall:
    name: str
    args: dict[str, Any]
    line: int


@dataclass
class RecipeCall:
    name: str
    args: list[Any]
    line: int


@dataclass
class Param:
    name: str
    default: Any
    line: int


@dataclass
class RecipeDecl:
    name: str
    params: list[Param]
    body: list[Any]
    line: int


@dataclass
class MachineDecl:
    name: str
    entries: dict[str, Any]
    line: int


@dataclass
class Module:
    machines: list[MachineDecl] = field(default_factory=list)
    recipes: dict[str, RecipeDecl] = field(default_factory=dict)
    globals: list[Let] = field(default_factory=list)

    def machine(self) -> MachineDecl | None:
        return self.machines[-1] if self.machines else None


# ---------------------------------------------------------------------------
# Parser
# ---------------------------------------------------------------------------


class Parser:
    def __init__(self, tokens: list[Token]):
        self.tokens = tokens
        self.pos = 0

    # -- token helpers ---------------------------------------------------
    @property
    def cur(self) -> Token:
        return self.tokens[self.pos]

    def peek(self, offset: int = 1) -> Token:
        idx = min(self.pos + offset, len(self.tokens) - 1)
        return self.tokens[idx]

    def at(self, kind: str, value: Any = None) -> bool:
        tok = self.cur
        return tok.kind == kind and (value is None or tok.value == value)

    def match(self, kind: str, value: Any = None) -> Token | None:
        if self.at(kind, value):
            tok = self.cur
            self.pos += 1
            return tok
        return None

    def expect(self, kind: str, value: Any = None, what: str | None = None) -> Token:
        tok = self.match(kind, value)
        if tok is None:
            want = what or (value if value is not None else kind)
            got = "end of file" if self.at("EOF") else repr(self.cur.text or self.cur.value)
            raise ParseError(f"expected {want}, got {got}", self.cur.line)
        return tok

    def skip_seps(self) -> None:
        while self.at("NL") or self.at("OP", ";"):
            self.pos += 1

    def skip_newlines(self) -> None:
        while self.at("NL"):
            self.pos += 1

    # -- module ----------------------------------------------------------
    def parse_module(self) -> Module:
        module = Module()
        self.skip_seps()
        while not self.at("EOF"):
            if self.at("KW", "machine"):
                decl = self.parse_machine()
                module.machines.append(decl)
            elif self.at("KW", "recipe"):
                decl = self.parse_recipe()
                if decl.name in module.recipes:
                    raise ParseError(f"duplicate recipe '{decl.name}'", decl.line)
                module.recipes[decl.name] = decl
            elif self.at("KW", "let"):
                module.globals.append(self.parse_let())
            else:
                raise ParseError(
                    "only `machine`, `recipe` and top-level `let` are allowed here",
                    self.cur.line,
                )
            self.skip_seps()
        if not module.recipes:
            raise ParseError("program defines no recipe", 1)
        return module

    def parse_machine(self) -> MachineDecl:
        line = self.expect("KW", "machine").line
        name = self.expect("IDENT", what="machine name").value
        self.skip_newlines()
        self.expect("OP", "{", what="'{'")
        entries: dict[str, Any] = {}
        self.skip_seps()
        while not self.at("OP", "}"):
            key_tok = self.expect("IDENT", what="machine setting")
            self.expect("OP", ":", what="':'")
            expr = self.parse_expr()
            if key_tok.value in entries:
                raise ParseError(f"duplicate machine setting '{key_tok.value}'", key_tok.line)
            entries[key_tok.value] = expr
            if not (self.at("NL") or self.at("OP", ";") or self.at("OP", "}")):
                raise ParseError(
                    f"unexpected {self.cur.text!r} after machine setting", self.cur.line
                )
            self.skip_seps()
        self.expect("OP", "}")
        return MachineDecl(name, entries, line)

    def parse_recipe(self) -> RecipeDecl:
        line = self.expect("KW", "recipe").line
        name = self.expect("IDENT", what="recipe name").value
        self.expect("OP", "(", what="'('")
        params: list[Param] = []
        if not self.at("OP", ")"):
            while True:
                pname = self.expect("IDENT", what="parameter name")
                default = None
                if self.match("OP", "="):
                    self.skip_newlines()
                    default = self.parse_expr()
                params.append(Param(pname.value, default, pname.line))
                if self.match("OP", ","):
                    self.skip_newlines()
                    continue
                break
        self.expect("OP", ")", what="')'")
        self.skip_newlines()
        body = self.parse_block()
        return RecipeDecl(name, params, body, line)

    def parse_block(self) -> list[Any]:
        self.expect("OP", "{", what="'{'")
        stmts: list[Any] = []
        self.skip_seps()
        while not self.at("OP", "}"):
            if self.at("EOF"):
                raise ParseError("unterminated block — missing '}'", self.cur.line)
            stmts.append(self.parse_statement())
            if not (self.at("NL") or self.at("OP", ";") or self.at("OP", "}")):
                raise ParseError(
                    f"unexpected {self.cur.text!r} after statement", self.cur.line
                )
            self.skip_seps()
        self.expect("OP", "}")
        return stmts

    # -- statements ------------------------------------------------------
    def parse_statement(self) -> Any:
        tok = self.cur
        if tok.kind == "KW":
            if tok.value == "let":
                return self.parse_let()
            if tok.value == "if":
                return self.parse_if()
            if tok.value == "repeat":
                return self.parse_repeat()
            if tok.value == "while":
                return self.parse_while()
            if tok.value == "parallel":
                self.pos += 1
                self.skip_newlines()
                return Parallel(self.parse_block(), tok.line)
            if tok.value == "wait":
                self.pos += 1
                return Wait(self.parse_expr(), tok.line)
            if tok.value == "log":
                self.pos += 1
                return Log(self.parse_expr(), tok.line)
            if tok.value == "assert":
                self.pos += 1
                cond = self.parse_expr()
                self.expect("OP", ",", what="',' after assert condition")
                return Assert(cond, self.parse_expr(), tok.line)
            if tok.value == "abort":
                self.pos += 1
                return Abort(self.parse_expr(), tok.line)
            if tok.value == "return":
                self.pos += 1
                if self.at("NL") or self.at("OP", "}") or self.at("OP", ";") or self.at("EOF"):
                    return Return(None, tok.line)
                return Return(self.parse_expr(), tok.line)
            if tok.value == "call":
                self.pos += 1
                name = self.expect("IDENT", what="recipe name").value
                return RecipeCall(name, self.parse_call_args(), tok.line)
            raise ParseError(f"unexpected keyword '{tok.value}'", tok.line)

        if tok.kind == "IDENT":
            if tok.value in OP_SPECS:
                return self.parse_op()
            if self.peek().kind == "OP" and self.peek().value == "=":
                self.pos += 1
                self.pos += 1  # '='
                self.skip_newlines()
                return Assign(tok.value, self.parse_value_expr(), tok.line)

        raise ParseError(f"cannot start a statement with {tok.text or tok.value!r}", tok.line)

    def parse_let(self) -> Let:
        line = self.expect("KW", "let").line
        name = self.expect("IDENT", what="variable name").value
        self.expect("OP", "=", what="'='")
        self.skip_newlines()
        return Let(name, self.parse_value_expr(), line)

    def parse_value_expr(self) -> Any:
        """`let shot = extract ...` captures a machine operation's record."""
        if self.cur.kind == "IDENT" and self.cur.value in OP_SPECS:
            return self.parse_op(terminator=False)
        return self.parse_expr()

    def parse_if(self) -> If:
        line = self.expect("KW", "if").line
        cond = self.parse_expr()
        self.skip_newlines()
        body = self.parse_block()
        orelse: list[Any] = []
        save = self.pos
        self.skip_newlines()
        if self.match("KW", "else"):
            self.skip_newlines()
            if self.at("KW", "if"):
                nested = self.parse_if()
                orelse = [nested]
            else:
                orelse = self.parse_block()
        else:
            self.pos = save
        return If(cond, body, orelse, line)

    def parse_repeat(self) -> Repeat:
        line = self.expect("KW", "repeat").line
        count = self.parse_expr()
        self.skip_newlines()
        return Repeat(count, self.parse_block(), line)

    def parse_while(self) -> While:
        line = self.expect("KW", "while").line
        cond = self.parse_expr()
        self.skip_newlines()
        return While(cond, self.parse_block(), line)

    def parse_op(self, terminator: bool = True) -> OpCall:
        tok = self.cur
        self.pos += 1
        spec = OP_SPECS[tok.value]
        args: dict[str, Any] = {}
        for i, arg in enumerate(spec.args):
            if arg.key is None:
                if arg.required:
                    args[f"_{i}"] = self.parse_expr()
                elif self._starts_expr():
                    args[f"_{i}"] = self.parse_expr()
                continue
            # allow a long operation to continue on the next line when that
            # line starts with the keyword we are looking for
            if (
                self.at("NL")
                and self.peek().kind == "IDENT"
                and self.peek().value == arg.key
            ):
                self.skip_newlines()
            if self.at("IDENT", arg.key):
                self.pos += 1
                self.skip_newlines()
                args[arg.key] = self.parse_arg_value(arg)
                continue
            if arg.required:
                raise ParseError(
                    f"`{tok.value}` expects `{arg.key} <{arg.dim}>`", self.cur.line
                )
        if terminator and not (
            self.at("NL") or self.at("OP", ";") or self.at("OP", "}") or self.at("EOF")
        ):
            raise ParseError(
                f"unexpected {self.cur.text or self.cur.value!r} after `{tok.value}`",
                self.cur.line,
            )
        return OpCall(tok.value, args, tok.line)

    def _starts_expr(self) -> bool:
        tok = self.cur
        if tok.kind in ("NUM", "STR"):
            return True
        if tok.kind == "IDENT":
            return True
        if tok.kind == "KW" and tok.value in ("true", "false", "not"):
            return True
        return tok.kind == "OP" and tok.value in ("(", "-")

    def parse_arg_value(self, spec: ArgSpec) -> Any:
        if spec.dim == "string" and self.cur.kind == "IDENT":
            tok = self.cur
            self.pos += 1
            return Literal(tok.value, tok.line)
        return self.parse_expr()

    # -- expressions -----------------------------------------------------
    def parse_expr(self) -> Any:
        return self.parse_or()

    def parse_or(self) -> Any:
        left = self.parse_and()
        while self.at("KW", "or"):
            line = self.cur.line
            self.pos += 1
            self.skip_newlines()
            left = Binary("or", left, self.parse_and(), line)
        return left

    def parse_and(self) -> Any:
        left = self.parse_not()
        while self.at("KW", "and"):
            line = self.cur.line
            self.pos += 1
            self.skip_newlines()
            left = Binary("and", left, self.parse_not(), line)
        return left

    def parse_not(self) -> Any:
        if self.at("KW", "not"):
            line = self.cur.line
            self.pos += 1
            self.skip_newlines()
            return Unary("not", self.parse_not(), line)
        return self.parse_comparison()

    def parse_comparison(self) -> Any:
        left = self.parse_additive()
        while self.cur.kind == "OP" and self.cur.value in ("==", "!=", "<", "<=", ">", ">="):
            op = self.cur.value
            line = self.cur.line
            self.pos += 1
            self.skip_newlines()
            left = Binary(op, left, self.parse_additive(), line)
        return left

    def parse_additive(self) -> Any:
        left = self.parse_multiplicative()
        while self.cur.kind == "OP" and self.cur.value in ("+", "-"):
            op = self.cur.value
            line = self.cur.line
            self.pos += 1
            self.skip_newlines()
            left = Binary(op, left, self.parse_multiplicative(), line)
        return left

    def parse_multiplicative(self) -> Any:
        left = self.parse_unary()
        while self.cur.kind == "OP" and self.cur.value in ("*", "/", "%"):
            op = self.cur.value
            line = self.cur.line
            self.pos += 1
            self.skip_newlines()
            left = Binary(op, left, self.parse_unary(), line)
        return left

    def parse_unary(self) -> Any:
        if self.at("OP", "-"):
            line = self.cur.line
            self.pos += 1
            return Unary("-", self.parse_unary(), line)
        return self.parse_postfix()

    def parse_postfix(self) -> Any:
        node = self.parse_primary()
        while self.at("OP", "."):
            line = self.cur.line
            self.pos += 1
            name = self.expect("IDENT", what="field name").value
            node = Field(node, name, line)
        return node

    def parse_primary(self) -> Any:
        tok = self.cur
        if tok.kind == "NUM":
            self.pos += 1
            return Literal(tok.value, tok.line)
        if tok.kind == "STR":
            self.pos += 1
            return Literal(tok.value, tok.line)
        if tok.kind == "KW" and tok.value in ("true", "false"):
            self.pos += 1
            return Literal(tok.value == "true", tok.line)
        if tok.kind == "IDENT":
            self.pos += 1
            if self.at("OP", "("):
                return BuiltinCall(tok.value, self.parse_call_args(), tok.line)
            return Var(tok.value, tok.line)
        if tok.kind == "OP" and tok.value == "(":
            self.pos += 1
            self.skip_newlines()
            expr = self.parse_expr()
            self.skip_newlines()
            self.expect("OP", ")", what="')'")
            return expr
        raise ParseError(f"expected an expression, got {tok.text or tok.value!r}", tok.line)

    def parse_call_args(self) -> list[Any]:
        self.expect("OP", "(", what="'('")
        args: list[Any] = []
        if not self.at("OP", ")"):
            while True:
                self.skip_newlines()
                args.append(self.parse_expr())
                self.skip_newlines()
                if self.match("OP", ","):
                    continue
                break
        self.expect("OP", ")", what="')'")
        return args


def parse(source: str) -> Module:
    return Parser(Lexer(source).tokenize()).parse_module()
