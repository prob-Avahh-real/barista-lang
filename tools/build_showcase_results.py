#!/usr/bin/env python3
"""Write the showcase payloads the IDE can show before the in-browser runtime is ready.

The files are replay data for the three guided demos. `tests/test_showcases.py`
rebuilds the same payloads and fails if these copies drift from the simulator.
"""

from __future__ import annotations

import json
from pathlib import Path

from crema import compile_source, run_source

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "src" / "crema" / "web"
RECIPES = ROOT / "src" / "crema" / "recipes"
OUT = WEB / "showcases" / "results"


def payload(code: str, seed: int = 7) -> dict:
    result = compile_source(code)
    diagnostics = [item.to_dict() for item in result.diagnostics]
    if not result.ok:
        return {"ok": False, "diagnostics": diagnostics, "trace": None}
    trace = run_source(code, seed=seed)
    return {
        "ok": trace["status"] == "ok",
        "diagnostics": diagnostics,
        "trace": trace,
    }


def main() -> None:
    manifest = json.loads((WEB / "showcases" / "manifest.json").read_text(encoding="utf-8"))
    OUT.mkdir(parents=True, exist_ok=True)
    for spec in manifest["showcases"]:
        if spec.get("recipe"):
            code = (RECIPES / spec["recipe"]).read_text(encoding="utf-8")
        else:
            code = (WEB / "showcases" / spec["file"]).read_text(encoding="utf-8")
        path = OUT / f"{spec['id']}.json"
        text = json.dumps(payload(code), ensure_ascii=False, separators=(",", ":"))
        path.write_text(text + "\n", encoding="utf-8")
        print(f"wrote {path.relative_to(ROOT)} ({path.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
