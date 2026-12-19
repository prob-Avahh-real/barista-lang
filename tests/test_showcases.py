"""Guided demos: a real espresso, a unit error, and a pressure cutoff."""

import json

from crema import compile_source, run_source
from crema.paths import recipes_dir, web_dir

WEB = web_dir()
RESULTS = WEB / "showcases" / "results"


def _stable(trace: dict) -> dict:
    return {key: trace[key] for key in ("status", "failure", "duration_s", "steps", "log", "samples", "metrics")}


def test_showcase_bundle_contains_recipe_source_not_html():
    payload = json.loads((WEB / "showcases.json").read_text(encoding="utf-8"))
    by_id = {item["id"]: item["code"] for item in payload["showcases"]}
    assert by_id["units"] == (WEB / "showcases" / "units.brew").read_text(encoding="utf-8")
    assert by_id["safety"] == (WEB / "showcases" / "safety.brew").read_text(encoding="utf-8")
    assert by_id["espresso"] == (recipes_dir() / "espresso.brew").read_text(encoding="utf-8")
    for code in by_id.values():
        assert "<!doctype html>" not in code.lower()
        assert "<html" not in code.lower()


def test_manifest_names_the_three_demos():
    manifest = json.loads((WEB / "showcases" / "manifest.json").read_text(encoding="utf-8"))
    specs = manifest["showcases"]
    assert [item["id"] for item in specs] == ["espresso", "units", "safety"]
    assert specs[0]["recipe"] == "espresso.brew"
    assert specs[1]["href"] == "/showcases/units.brew"
    assert specs[2]["href"] == "/showcases/safety.brew"


def test_units_demo_is_rejected_at_compile_time():
    code = (WEB / "showcases" / "units.brew").read_text(encoding="utf-8")
    result = compile_source(code)
    assert result.ok is False
    error = result.errors[0]
    assert error.line == 11
    assert "cannot add" in error.message
    assert "°C" in error.message
    cached = json.loads((RESULTS / "units.json").read_text(encoding="utf-8"))
    assert cached["ok"] is False
    assert cached["trace"] is None
    assert cached["diagnostics"] == [item.to_dict() for item in result.diagnostics]


def test_safety_demo_compiles_then_trips_overpressure():
    code = (WEB / "showcases" / "safety.brew").read_text(encoding="utf-8")
    result = compile_source(code)
    assert result.ok, [item.render() for item in result.errors]
    assert result.warnings == []
    trace = run_source(code, seed=7)
    assert trace["status"] == "fault"
    assert "overpressure" in trace["failure"]["message"]
    source_line = code.splitlines()[trace["failure"]["line"] - 1]
    assert "extract" in source_line
    assert trace["samples"][-1]["pressure"] > 12.25
    cached = json.loads((RESULTS / "safety.json").read_text(encoding="utf-8"))
    assert _stable(cached["trace"]) == _stable(trace)


def test_espresso_replay_matches_the_shipped_recipe():
    code = (recipes_dir() / "espresso.brew").read_text(encoding="utf-8")
    trace = run_source(code, seed=7)
    cached = json.loads((RESULTS / "espresso.json").read_text(encoding="utf-8"))
    assert cached["ok"] is True
    assert _stable(cached["trace"]) == _stable(trace)
    assert abs(trace["metrics"]["shot"]["yield_g"] - 36) < 0.5
