"""Command line interface: crema check / run / serve."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from . import compile_source, run_source
from .errors import CompileFailure
from .sema import const_eval
from .syntax import Lexer, Parser
from .values import Quantity, fmt


def parse_param(text: str) -> Any:
    """Parse `dose=18g` / `step=12` / `label="house"` value side."""
    tokens = Lexer(text).tokenize()
    parser = Parser(tokens)
    expr = parser.parse_expr()
    parser.skip_seps()
    if not parser.at("EOF"):
        raise ValueError(f"trailing input in value {text!r}")
    return const_eval(expr, {})


def load(path: str) -> str:
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"no such file: {path}")
    return p.read_text(encoding="utf-8")


def print_diagnostics(diags: list[Any]) -> None:
    for d in diags:
        mark = "×" if d.severity == "error" else "!"
        where = f"line {d.line}" if d.line is not None else "file"
        print(f"  {mark} {d.code} {where}: {d.message}")


def cmd_check(args: argparse.Namespace) -> int:
    source = load(args.file)
    result = compile_source(source)
    if args.json:
        print(json.dumps([d.to_dict() for d in result.diagnostics], indent=2, ensure_ascii=False))
    else:
        if result.diagnostics:
            print_diagnostics(result.diagnostics)
        if result.ok:
            print(
                f"OK  {Path(args.file).name} — "
                f"{len(result.module.recipes)} recipe(s), "
                f"{len(result.warnings)} warning(s)"
            )
    return 0 if result.ok else 2


def cmd_run(args: argparse.Namespace) -> int:
    source = load(args.file)
    params: dict[str, Any] = {}
    for raw in args.set or []:
        if "=" not in raw:
            print(f"error: --set expects name=value, got {raw!r}", file=sys.stderr)
            return 2
        name, value = raw.split("=", 1)
        try:
            params[name.strip()] = parse_param(value)
        except Exception as exc:  # noqa: BLE001 - surface the user's typo
            print(f"error: cannot parse --set {raw!r}: {exc}", file=sys.stderr)
            return 2

    result = compile_source(source)
    if result.diagnostics and not args.quiet:
        print_diagnostics(result.diagnostics)
    if not result.ok:
        return 2

    try:
        trace = run_source(
            source, recipe=args.recipe, params=params, seed=args.seed, budget=args.budget
        )
    except CompileFailure as exc:
        print_diagnostics(exc.diagnostics)
        return 2

    if args.trace:
        Path(args.trace).write_text(
            json.dumps(trace, indent=2, ensure_ascii=False), encoding="utf-8"
        )
    if args.json:
        print(json.dumps(trace, indent=2, ensure_ascii=False))
        return 0 if trace["status"] == "ok" else 1

    print_trace(trace, path=args.file)
    return 0 if trace["status"] == "ok" else 1


def print_trace(trace: dict[str, Any], path: str = "") -> None:
    prog = trace["program"]
    print(f"CREMA · {Path(path).name or 'inline'} · recipe {prog['recipe']}")
    print(
        f"machine {prog['machine']} · grinder {prog['grinder']} · "
        f"seed {prog['seed']} · {trace['duration_s']:.1f} s simulated"
    )
    print()
    for step in trace["steps"]:
        end = step["end"] if step["end"] is not None else trace["duration_s"]
        spent = max(0.0, end - step["start"])
        mark = "×" if step["status"] != "ok" else " "
        print(f"{step['start']:6.1f}s {mark} {step['label']:<38} {spent:5.1f}s")
    print()
    for entry in trace["log"]:
        print(f"  log {entry['t']:6.1f}s  {entry['message']}")
    metrics = trace["metrics"]
    shot = metrics.get("shot")
    if shot:
        print(
            f"  shot   {shot['yield_g']:.1f} g in {shot['time_s']:.1f} s · "
            f"ratio {shot['ratio']:.2f} · {shot['brew_temp_c']:.1f} °C · "
            f"quality {shot['quality']:.1f}/100"
        )
    milk = metrics.get("milk")
    if milk:
        print(
            f"  milk   {milk['volume_ml']:.0f} ml → {milk['temp_c']:.1f} °C · "
            f"foam {milk['foam']:.2f}"
        )
    if metrics.get("cup_ml"):
        print(f"  cup    {metrics['cup_ml']:.0f} ml")
    if trace["status"] != "ok":
        failure = trace["failure"] or {}
        where = f"line {failure.get('line')}: " if failure.get("line") else ""
        print(f"\n  FAILED [{trace['status']}] {where}{failure.get('message', '')}")
    else:
        print(f"\n  OK — {trace['duration_s']:.1f} s")


def cmd_serve(args: argparse.Namespace) -> int:
    from .server import serve

    serve(host=args.host, port=args.port, open_browser=args.open)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="crema",
        description="Crema — program, check and simulate smart barista machines.",
    )
    parser.add_argument("--version", action="version", version="crema 0.1.0")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_check = sub.add_parser("check", help="parse and check a .brew program")
    p_check.add_argument("file")
    p_check.add_argument("--json", action="store_true", help="machine-readable diagnostics")
    p_check.set_defaults(func=cmd_check)

    p_run = sub.add_parser("run", help="run a .brew program on the virtual machine")
    p_run.add_argument("file")
    p_run.add_argument("--recipe", help="recipe name (default: main or the only one)")
    p_run.add_argument(
        "--set", action="append", metavar="NAME=VALUE", help="override a recipe parameter"
    )
    p_run.add_argument("--seed", type=int, default=7)
    p_run.add_argument("--budget", type=float, default=600.0, help="simulated seconds")
    p_run.add_argument("--trace", help="write the full JSON trace here")
    p_run.add_argument("--json", action="store_true", help="print the trace as JSON")
    p_run.add_argument("--quiet", action="store_true", help="suppress warnings")
    p_run.set_defaults(func=cmd_run)

    p_serve = sub.add_parser("serve", help="start the browser IDE")
    p_serve.add_argument("--host", default="127.0.0.1")
    p_serve.add_argument("--port", type=int, default=8765)
    p_serve.add_argument("--open", action="store_true", help="open the browser")
    p_serve.set_defaults(func=cmd_serve)

    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except FileNotFoundError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
