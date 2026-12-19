import pytest

from crema import compile_source, run_source
from crema.errors import CompileFailure
from crema.values import Quantity

ESPRESSO = """
machine M { boiler: 93C
  ambient: 21C
  max_pressure: 12bar }

recipe main(dose_g = 18g) {
  ready within 1C
  grind dose_g at 12
  tamp 12N
  preinfuse 3s at 3bar
  let shot = extract at 9bar to dose_g * 2 timeout 40s
  assert shot.ok, "shot timed out"
  log shot.quality
  serve "espresso"
}
"""


def test_espresso_run_produces_a_good_shot():
    trace = run_source(ESPRESSO)
    assert trace["status"] == "ok", trace["failure"]
    shot = trace["metrics"]["shot"]
    assert 35.5 <= shot["yield_g"] <= 36.5
    assert 20 <= shot["time_s"] <= 35
    assert shot["ratio"] == pytest.approx(2.0, abs=0.02)
    assert shot["quality"] > 90
    assert trace["metrics"]["cup_ml"] == pytest.approx(36, abs=1)
    assert len(trace["samples"]) > 100


def test_runs_are_deterministic_for_a_seed():
    a = run_source(ESPRESSO, seed=11)
    b = run_source(ESPRESSO, seed=11)
    assert a["samples"] == b["samples"]
    assert a["metrics"] == b["metrics"]
    assert a["steps"] == b["steps"]


def test_different_seeds_change_the_noise():
    a = run_source(ESPRESSO, seed=1)
    b = run_source(ESPRESSO, seed=2)
    assert a["samples"] != b["samples"]


def test_parameter_override():
    trace = run_source(ESPRESSO, params={"dose_g": Quantity(20, "mass")})
    assert trace["status"] == "ok"
    assert trace["metrics"]["shot"]["yield_g"] == pytest.approx(40, abs=0.5)
    assert trace["recipe_params"]["dose_g"] == "20 g"


def test_assert_failure_is_reported_with_line():
    trace = run_source("recipe main() {\n  assert 1 > 2, \"nope\"\n}")
    assert trace["status"] == "assert_failed"
    assert trace["failure"]["line"] == 2
    assert trace["failure"]["message"] == "nope"


def test_abort_is_reported():
    trace = run_source('recipe main() { abort "stop now" }')
    assert trace["status"] == "error"
    assert "stop now" in trace["failure"]["message"]


def test_overpressure_trips_a_machine_fault():
    trace = run_source(
        "machine M { max_pressure: 12bar }\n"
        "recipe main() {\n"
        "  grind 18g at 12\n"
        "  tamp 12N\n"
        "  extract at 14bar to 36g timeout 20s\n"
        "}"
    )
    assert trace["status"] == "fault"
    assert "overpressure" in trace["failure"]["message"]
    assert trace["failure"]["line"] == 5
    assert trace["samples"][-1]["pressure"] > 12.25


def test_empty_basket_fault():
    trace = run_source("recipe main() { extract at 9bar to 36g timeout 20s }")
    assert trace["status"] == "fault"
    assert "basket is empty" in trace["failure"]["message"]


def test_parallel_steps_overlap_in_time():
    code = """
recipe main() {
  grind 18g at 12
  tamp 12N
  parallel {
    extract at 9bar to 36g timeout 40s
    steam 150ml to 62C froth 0.5
  }
}
"""
    trace = run_source(code)
    assert trace["status"] == "ok", trace["failure"]
    extract = next(s for s in trace["steps"] if s["op"] == "extract")
    steam = next(s for s in trace["steps"] if s["op"] == "steam")
    assert extract["start"] < steam["end"] and steam["start"] < extract["end"]


def test_recipe_call():
    code = """
recipe shot(d = 18g) {
  grind d at 12
  tamp 12N
  extract at 9bar to d * 2 timeout 40s
}
recipe main() {
  call shot(18g)
}
"""
    trace = run_source(code)
    assert trace["status"] == "ok", trace["failure"]
    assert trace["metrics"]["shot"]["yield_g"] == pytest.approx(36, abs=0.5)
    assert any(s["op"] == "call" for s in trace["steps"])


def test_repeat_produces_two_shots_in_one_cup():
    code = """
recipe main() {
  repeat 2 {
    grind 18g at 12
    tamp 12N
    extract at 9bar to 36g timeout 40s
  }
}
"""
    trace = run_source(code)
    assert trace["status"] == "ok", trace["failure"]
    assert trace["metrics"]["cup_ml"] == pytest.approx(72, abs=2)
    assert trace["metrics"]["shot"]["yield_g"] == pytest.approx(36, abs=0.5)


def test_budget_exceeded():
    trace = run_source("recipe main() { repeat 50 { wait 20s } }", budget=100)
    assert trace["status"] == "budget_exceeded"


def test_unknown_recipe_is_an_error():
    trace = run_source(ESPRESSO, recipe="missing")
    assert trace["status"] == "error"
    assert "unknown recipe" in trace["failure"]["message"]


def test_compile_failure_raises():
    with pytest.raises(CompileFailure):
        run_source("recipe main() { log nope }")


def test_return_exits_recipe_early():
    trace = run_source(
        "recipe main() {\n  log \"a\"\n  return\n  log \"b\"\n}"
    )
    assert trace["status"] == "ok"
    assert [e["message"] for e in trace["log"]] == ["a"]


def test_while_loop_runs_and_terminates():
    trace = run_source(
        "let i = 0\n"
        "recipe main() {\n"
        "  while i < 3 {\n"
        "    log i\n"
        "    i = i + 1\n"
        "  }\n"
        "}"
    )
    assert trace["status"] == "ok"
    assert [e["message"] for e in trace["log"]] == ["0", "1", "2"]


def test_trace_shape():
    trace = run_source(ESPRESSO)
    assert trace["schema"] == "crema.trace/1"
    assert trace["program"]["recipe"] == "main"
    for step in trace["steps"]:
        assert set(step) >= {"id", "task", "op", "label", "start", "end", "status"}
    assert trace["samples"][0]["t"] <= 0.2
