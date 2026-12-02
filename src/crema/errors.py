"""Error and diagnostic types shared by every stage of the pipeline."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class Diagnostic:
    """A single compiler message. Never raised, always collected."""

    severity: str = "error"  # error | warning
    code: str = "E000"
    message: str = ""
    line: int | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "severity": self.severity,
            "code": self.code,
            "message": self.message,
            "line": self.line,
        }

    def render(self) -> str:
        where = f"line {self.line}: " if self.line is not None else ""
        return f"{self.severity} {self.code} {where}{self.message}"


@dataclass
class CompileResult:
    module: Any = None
    diagnostics: list[Diagnostic] = field(default_factory=list)

    @property
    def errors(self) -> list[Diagnostic]:
        return [d for d in self.diagnostics if d.severity == "error"]

    @property
    def warnings(self) -> list[Diagnostic]:
        return [d for d in self.diagnostics if d.severity == "warning"]

    @property
    def ok(self) -> bool:
        return not self.errors


class CremaError(Exception):
    """Base class for every fatal, single-cause failure."""

    code = "E000"

    def __init__(self, message: str, line: int | None = None):
        super().__init__(message)
        self.message = message
        self.line = line

    def to_dict(self) -> dict[str, Any]:
        return {
            "severity": "error",
            "code": self.code,
            "message": self.message,
            "line": self.line,
        }

    def __str__(self) -> str:
        if self.line is not None:
            return f"line {self.line}: {self.message}"
        return self.message


class LexError(CremaError):
    code = "E001"


class ParseError(CremaError):
    code = "E002"


class UnitError(CremaError):
    code = "E003"


class SemaError(CremaError):
    code = "E101"


class MachineFault(CremaError):
    """The simulated (or real) machine refused / tripped a safety limit."""

    code = "E201"


class RuntimeFault(CremaError):
    code = "E301"


class AssertionFailure(RuntimeFault):
    code = "E302"


class BudgetExceeded(RuntimeFault):
    code = "E303"


class CompileFailure(Exception):
    """Raised by run_source when the program has static errors."""

    def __init__(self, diagnostics: list[Diagnostic]):
        super().__init__(diagnostics[0].message if diagnostics else "compile failed")
        self.diagnostics = diagnostics

    def to_dict(self) -> list[dict[str, Any]]:
        return [d.to_dict() for d in self.diagnostics]
