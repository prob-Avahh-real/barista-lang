"""Units, quantities and the arithmetic rules the whole system shares.

Canonical dimensions (not symbols) are stored on a Quantity:

    mass -> g      volume -> ml     time -> s
    temp -> °C     pressure -> bar  force -> N

Literal suffixes are converted once at lex time, so `1kg` and `1000g` are the
same value and every later comparison is exact within float tolerance.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

from .errors import UnitError

# suffix -> (factor to canonical, dimension)
UNITS: dict[str, tuple[float, str]] = {
    "mg": (0.001, "mass"),
    "g": (1.0, "mass"),
    "kg": (1000.0, "mass"),
    "ml": (1.0, "volume"),
    "cl": (10.0, "volume"),
    "l": (1000.0, "volume"),
    "ms": (0.001, "time"),
    "s": (1.0, "time"),
    "min": (60.0, "time"),
    "C": (1.0, "temp"),
    "bar": (1.0, "pressure"),
    "kPa": (0.01, "pressure"),
    "N": (1.0, "force"),
}

SYMBOL: dict[str | None, str] = {
    "mass": "g",
    "volume": "ml",
    "time": "s",
    "temp": "°C",
    "pressure": "bar",
    "force": "N",
    None: "",
}

LABEL: dict[str, str] = {
    "mass": "mass",
    "volume": "volume",
    "time": "time",
    "temp": "temperature",
    "pressure": "pressure",
    "force": "force",
}

DIMENSIONS = tuple(SYMBOL)  # includes None


def canonical(suffix: str, amount: float) -> "Quantity":
    if suffix not in UNITS:
        raise UnitError(f"unknown unit '{suffix}'")
    factor, dim = UNITS[suffix]
    return Quantity(amount * factor, dim)


@dataclass(frozen=True)
class Quantity:
    """A magnitude in a canonical dimension; `unit=None` is a plain number."""

    mag: float
    unit: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "mag", float(self.mag))

    # -- helpers ---------------------------------------------------------
    def is_scalar(self) -> bool:
        return self.unit is None

    def require(self, dim: str | None, where: str = "") -> float:
        if self.unit != dim:
            want = SYMBOL.get(dim, "number")
            got = SYMBOL.get(self.unit, "number")
            suffix = f" ({where})" if where else ""
            raise UnitError(f"expected {want}, got {got}{suffix}")
        return self.mag

    # -- arithmetic ------------------------------------------------------
    def __add__(self, other: Any) -> "Quantity":
        other = as_quantity(other, "addition")
        unit = add_units(self.unit, other.unit)
        return Quantity(self.mag + other.mag, unit)

    def __sub__(self, other: Any) -> "Quantity":
        other = as_quantity(other, "subtraction")
        unit = add_units(self.unit, other.unit)
        return Quantity(self.mag - other.mag, unit)

    def __mul__(self, other: Any) -> "Quantity":
        other = as_quantity(other, "multiplication")
        return Quantity(self.mag * other.mag, mul_units(self.unit, other.unit))

    def __truediv__(self, other: Any) -> "Quantity":
        other = as_quantity(other, "division")
        if other.mag == 0:
            raise UnitError("division by zero")
        return Quantity(self.mag / other.mag, div_units(self.unit, other.unit))

    def __mod__(self, other: Any) -> "Quantity":
        other = as_quantity(other, "modulo")
        unit = add_units(self.unit, other.unit)
        if other.mag == 0:
            raise UnitError("modulo by zero")
        return Quantity(self.mag % other.mag, unit)

    def __neg__(self) -> "Quantity":
        return Quantity(-self.mag, self.unit)

    def __pos__(self) -> "Quantity":
        return self

    # -- reflected arithmetic (2 * 18g, 100 - 5g, ...) --------------------
    def __radd__(self, other: Any) -> "Quantity":
        return self + other

    def __rsub__(self, other: Any) -> "Quantity":
        return as_quantity(other, "subtraction") - self

    def __rmul__(self, other: Any) -> "Quantity":
        return self * other

    def __rtruediv__(self, other: Any) -> "Quantity":
        return as_quantity(other, "division") / self

    def __rmod__(self, other: Any) -> "Quantity":
        return as_quantity(other, "modulo") % self

    # -- comparison ------------------------------------------------------
    def _cmp(self, other: Any, op: str) -> bool:
        other = as_quantity(other, "comparison")
        if self.unit != other.unit:
            raise UnitError(
                f"cannot compare {SYMBOL.get(self.unit, 'number')} with "
                f"{SYMBOL.get(other.unit, 'number')}"
            )
        a, b = self.mag, other.mag
        return {
            "<": a < b,
            "<=": a <= b,
            ">": a > b,
            ">=": a >= b,
            "==": math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-9),
            "!=": not math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-9),
        }[op]

    def __lt__(self, other: Any) -> bool:
        return self._cmp(other, "<")

    def __le__(self, other: Any) -> bool:
        return self._cmp(other, "<=")

    def __gt__(self, other: Any) -> bool:
        return self._cmp(other, ">")

    def __ge__(self, other: Any) -> bool:
        return self._cmp(other, ">=")


def as_quantity(value: Any, context: str) -> Quantity:
    """Coerce a bare int/float to a scalar; refuse bools and strings."""
    if isinstance(value, bool):
        raise UnitError(f"cannot use a boolean in {context}")
    if isinstance(value, Quantity):
        return value
    if isinstance(value, (int, float)):
        return Quantity(float(value))
    raise UnitError(f"cannot use {type(value).__name__} in {context}")


def add_units(a: str | None, b: str | None) -> str | None:
    if a != b:
        raise UnitError(
            f"cannot add {SYMBOL.get(a, 'number')} and {SYMBOL.get(b, 'number')}"
        )
    return a


def mul_units(a: str | None, b: str | None) -> str | None:
    if a is not None and b is not None:
        raise UnitError(
            f"cannot multiply {SYMBOL[a]} by {SYMBOL[b]} — scale one side first"
        )
    return a or b


def div_units(a: str | None, b: str | None) -> str | None:
    if b is None:
        return a
    if a == b:
        return None
    if a is None:
        raise UnitError(f"cannot divide a number by {SYMBOL[b]}")
    raise UnitError(f"cannot divide {SYMBOL[a]} by {SYMBOL[b]}")


# -- display -------------------------------------------------------------


def fmt_number(x: float) -> str:
    if not math.isfinite(x):
        return str(x)
    ax = abs(x)
    if ax >= 100:
        s = f"{x:.0f}"
    elif ax >= 10:
        s = f"{x:.1f}"
    elif ax >= 1:
        s = f"{x:.1f}"
    elif ax >= 0.01:
        s = f"{x:.2f}"
    else:
        s = f"{x:.3f}"
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    return s or "0"


def fmt(value: Any) -> str:
    """Human-readable form used in logs, CLI output and trace payloads."""
    if isinstance(value, Quantity):
        num = fmt_number(value.mag)
        sym = SYMBOL.get(value.unit, "")
        return f"{num} {sym}".strip()
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, str):
        return value
    if value is None:
        return "—"
    if isinstance(value, dict):
        inner = ", ".join(f"{k}={fmt(v)}" for k, v in value.items())
        return "{" + inner + "}"
    if isinstance(value, list):
        return "[" + ", ".join(fmt(v) for v in value) + "]"
    return str(value)


def quantity(mag: float, unit: str | None) -> Quantity:
    return Quantity(mag, unit)


def type_of(value: Any) -> str:
    """Runtime type tag used for records and diagnostics."""
    if isinstance(value, Quantity):
        return value.unit or "scalar"
    if isinstance(value, bool):
        return "bool"
    if isinstance(value, str):
        return "string"
    if isinstance(value, dict):
        return "record"
    if value is None:
        return "void"
    return "unknown"
