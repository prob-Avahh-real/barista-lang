import pytest

from crema import compile_source

BASE = """
machine M {
  boiler: 93C
  ambient: 21C
  max_pressure: 12bar
  grinder: "Test"
}

recipe main() {
  ready
  grind 18g at 12
  tamp 12N
  preinfuse 2s at 3bar
  extract at 9bar to 36g timeout 40s
  serve "espresso"
}
"""


def codes(source):
    return [(d.code, d.severity) for d in compile_source(source).diagnostics]


def errors(source):
    return [d for d in compile_source(source).diagnostics if d.severity == "error"]


def warnings(source):
    return [d for d in compile_source(source).diagnostics if d.severity == "warning"]


def test_base_program_is_clean():
    result = compile_source(BASE)
    assert result.ok
    assert result.diagnostics == []


def test_unknown_identifier():
    errs = errors("recipe main() { log nope }")
    assert [e.code for e in errs] == ["E102"] or [e.code for e in errs] == ["E110"]
    assert "nope" in errs[0].message


def test_unit_mismatch_in_arithmetic():
    errs = errors("recipe main() { let x = 18g + 93C }")
    assert any("cannot add" in e.message for e in errs)


def test_unit_mismatch_in_op_argument():
    errs = errors("recipe main() { grind 18C at 12 }")
    assert any(e.code == "E112" and "mass" in e.message for e in errs)


def test_wait_needs_time():
    errs = errors("recipe main() { wait 5 }")
    assert any(e.code == "E110" for e in errs)


def test_assert_needs_boolean_and_text():
    errs = errors('recipe main() { assert 1, 2 }')
    assert any("`assert` needs a condition" in e.message for e in errs)


def test_unknown_machine_setting():
    errs = errors('machine M { boilr: 93C }\nrecipe main() { }')
    assert any(e.code == "E120" for e in errs)


def test_wrong_machine_value_type():
    errs = errors('machine M { boiler: "hot" }\nrecipe main() { }')
    assert any(e.code == "E122" for e in errs)


def test_unsafe_boiler_target():
    errs = errors("machine M { boiler: 99C }\nrecipe main() { }")
    assert any(e.code == "E123" for e in errs)


def test_unsafe_max_pressure():
    errs = errors("machine M { max_pressure: 20bar }\nrecipe main() { }")
    assert any(e.code == "E124" for e in errs)


def test_required_param_order():
    errs = errors("recipe sub(a = 1, b) { }\nrecipe main() { }")
    assert any(e.code == "E105" for e in errs)


def test_call_argument_type():
    errs = errors("recipe sub(d = 18g) { }\nrecipe main() { call sub(18C) }")
    assert any(e.code == "E113" for e in errs)


def test_let_inside_parallel_is_rejected():
    errs = errors("recipe main() { parallel { let x = 1 } }")
    assert any("not allowed inside `parallel`" in e.message for e in errs)


def test_assignment_type_is_checked():
    errs = errors("let x = 1\nrecipe main() { x = 18g }")
    assert any("cannot assign" in e.message for e in errs)


def test_unknown_record_field_lists_available_fields():
    errs = errors(
        "recipe main() { grind 18g at 12\n"
        "  tamp 12N\n"
        "  let shot = extract at 9bar to 36g timeout 20s\n"
        "  log shot.bitterness }"
    )
    assert any("has no field" in e.message for e in errs)


def test_extract_without_tamp_warns():
    got = warnings("recipe main() { extract at 9bar to 36g timeout 20s }")
    assert any(w.code == "W101" for w in got)


def test_extract_without_ready_warns():
    got = warnings(
        "recipe main() { grind 18g at 12\n tamp 12N\n"
        " extract at 9bar to 36g timeout 20s }"
    )
    assert any(w.code == "W105" for w in got)


def test_scalding_steam_target_warns_then_errors():
    got = warnings("recipe main() { steam 150ml to 73C }")
    assert any(w.code == "W102" for w in got)
    errs = errors("recipe main() { steam 150ml to 80C }")
    assert any(e.code == "E114" for e in errs)


def test_grind_step_range_warns():
    got = warnings("recipe main() { grind 18g at 55 }")
    assert any(w.code == "W104" for w in got)


def test_long_extract_warns():
    got = warnings(
        "recipe main() { grind 18g at 12\n tamp 12N\n ready\n"
        " extract at 9bar to 36g timeout 90s }"
    )
    assert any(w.code == "W103" for w in got)


def test_parallel_accepts_effect_statements():
    result = compile_source(
        "recipe main() { parallel { steam 150ml to 60C\n purge } }"
    )
    assert result.ok


def test_recipe_call_arity():
    errs = errors(
        "recipe sub(d = 18g) { }\nrecipe main() { call sub(18g, 2) }"
    )
    assert any("takes 1 argument" in e.message for e in errs)


def test_duplicate_parameter():
    errs = errors("recipe sub(a = 1, a = 2) { }\nrecipe main() { }")
    assert any(e.code == "E104" for e in errs)


def test_multiple_errors_are_collected():
    errs = errors("recipe main() { log a\n log b\n log c }")
    assert len([e for e in errs if e.code == "E110"]) == 3


@pytest.mark.parametrize(
    "source,expected",
    [
        ("recipe main() { log 1 + 2 }", True),
        ("recipe main() { log \"a\" == \"a\" }", True),
        ("recipe main() { log 1 == \"a\" }", False),
        ("recipe main() { log true and false }", True),
    ],
)
def test_expression_typing(source, expected):
    errs = errors(source)
    assert (not errs) is expected
