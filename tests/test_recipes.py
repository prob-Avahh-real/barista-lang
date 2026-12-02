"""Every shipped recipe must compile cleanly and actually brew something."""

from pathlib import Path

import pytest

from crema import compile_source, run_source
from crema.paths import recipes_dir

RECIPES = sorted(recipes_dir().glob("*.brew"))


def test_cookbook_is_not_empty():
    assert RECIPES, f"no .brew files under {recipes_dir()}"


@pytest.mark.parametrize("path", RECIPES, ids=[p.name for p in RECIPES])
def test_recipe_compiles_without_diagnostics(path: Path):
    result = compile_source(path.read_text(encoding="utf-8"))
    assert result.ok, [d.render() for d in result.errors]
    assert result.warnings == [], [d.render() for d in result.warnings]


@pytest.mark.parametrize("path", RECIPES, ids=[p.name for p in RECIPES])
def test_recipe_runs(path: Path):
    code = path.read_text(encoding="utf-8")
    module = compile_source(code).module
    name = "main" if "main" in module.recipes else next(iter(module.recipes))
    trace = run_source(code, recipe=name)
    assert trace["status"] == "ok", trace["failure"]
    assert trace["metrics"]["cup_ml"] > 20
    assert trace["duration_s"] > 5


def test_espresso_hits_the_target_recipe():
    code = (recipes_dir() / "espresso.brew").read_text(encoding="utf-8")
    trace = run_source(code)
    shot = trace["metrics"]["shot"]
    assert shot["yield_g"] == pytest.approx(36, abs=0.5)
    assert shot["ratio"] == pytest.approx(2.0, abs=0.03)
    assert shot["quality"] > 90


def test_latte_steams_milk_and_pours():
    code = (recipes_dir() / "latte.brew").read_text(encoding="utf-8")
    trace = run_source(code)
    milk = trace["metrics"]["milk"]
    assert milk["temp_c"] == pytest.approx(62, abs=1)
    assert milk["foam"] > 0.3
    assert trace["metrics"]["cup_ml"] == pytest.approx(156, abs=4)


def test_coarse_grind_is_diagnosed_as_underextracted():
    code = (recipes_dir() / "dial_in.brew").read_text(encoding="utf-8")
    trace = run_source(code, params={"step": 20})  # scalar override
    shot = trace["metrics"]["shot"]
    assert shot["time_s"] < 15
    assert shot["quality"] < 60
    assert any("below 60" in e["message"] for e in trace["log"])


def test_double_serves_two_shots():
    code = (recipes_dir() / "double.brew").read_text(encoding="utf-8")
    trace = run_source(code)
    assert trace["metrics"]["cup_ml"] == pytest.approx(72, abs=2)
