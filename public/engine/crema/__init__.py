"""Crema — a programming system for smart barista machines.

    import crema
    result = crema.run_source(open("recipes/espresso.brew").read())
    print(result["status"], result["metrics"]["shot"]["quality"])
"""

from __future__ import annotations

from typing import Any

from .errors import CompileFailure, CremaError, Diagnostic
from .runtime import run_trace
from .sema import check
from .syntax import parse

__version__ = "0.1.0"

__all__ = [
    "compile_source",
    "check_source",
    "run_source",
    "CompileFailure",
    "CremaError",
    "__version__",
]


def compile_source(source: str) -> Any:
    """Parse + check. Never raises for user errors; returns CompileResult."""
    from .errors import CompileResult

    try:
        module = parse(source)
    except CremaError as exc:
        return CompileResult(None, [Diagnostic("error", exc.code, exc.message, exc.line)])
    diags = check(module)
    return CompileResult(module, diags)


def check_source(source: str) -> list[dict[str, Any]]:
    result = compile_source(source)
    return [d.to_dict() for d in result.diagnostics]


def run_source(
    source: str,
    recipe: str | None = None,
    params: dict[str, Any] | None = None,
    seed: int = 7,
    budget: float = 600.0,
) -> dict[str, Any]:
    result = compile_source(source)
    if not result.ok:
        raise CompileFailure(result.diagnostics)
    trace = run_trace(result.module, recipe=recipe, params=params, seed=seed, budget=budget)
    trace["diagnostics"] = [d.to_dict() for d in result.diagnostics]
    return trace
