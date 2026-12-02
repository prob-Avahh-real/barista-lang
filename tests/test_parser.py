import pytest

from crema.errors import LexError, ParseError
from crema.sema import const_eval
from crema.syntax import Binary, Lexer, Parser, parse
from crema.values import Quantity


def test_number_units_and_identifiers():
    tokens = Lexer("grind 18g at 12 # note\n").tokenize()
    kinds = [t.kind for t in tokens]
    assert kinds == ["IDENT", "NUM", "IDENT", "NUM", "NL", "EOF"]
    assert tokens[1].value == Quantity(18, "mass")
    assert tokens[3].value == Quantity(12)


def test_unknown_unit_is_a_lex_error():
    with pytest.raises(LexError, match="unknown unit 'oz'"):
        Lexer("18oz").tokenize()


def test_newlines_are_ignored_inside_parentheses():
    tokens = Lexer("recipe r(a = 1,\n b = 2) { }").tokenize()
    assert all(not (t.kind == "NL" and t.line == 1) for t in tokens)


def test_comments_and_strings():
    module = parse(
        'machine M { grinder: "Niche \\"Zero\\"" }\n'
        "recipe main() { log \"hi\\nthere\" }\n"
    )
    assert module.machine().name == "M"
    assert module.recipes["main"].body[0].expr.value == "hi\nthere"


def test_operator_precedence():
    parser = Parser(Lexer("1 + 2 * 3").tokenize())
    expr = parser.parse_expr()
    assert isinstance(expr, Binary)
    assert const_eval(expr) == Quantity(7)


def test_trailing_operator_continues_a_line():
    module = parse("let x = 18g +\n 2g\nrecipe main() { log x }\n")
    assert module.globals[0].expr.op == "+"


def test_capture_op_after_let():
    module = parse(
        "recipe main() {\n"
        "  grind 18g at 12\n"
        "  tamp 12N\n"
        "  let shot = extract at 9bar to 36g timeout 40s\n"
        "  log shot.quality\n"
        "}\n"
    )
    let = module.recipes["main"].body[2]
    assert let.expr.name == "extract"
    assert set(let.expr.args) == {"at", "to", "timeout"}


def test_if_else_if_chain():
    module = parse(
        "recipe main() {\n"
        "  if 1 < 0 { log \"a\" } else if 1 < 2 { log \"b\" } else { log \"c\" }\n"
        "}\n"
    )
    stmt = module.recipes["main"].body[0]
    assert stmt.orelse[0].__class__.__name__ == "If"


def test_op_arguments_may_continue_on_the_next_line():
    module = parse(
        "recipe main() {\n"
        "  let shot = extract at 9bar\n"
        "    to 36g\n"
        "    timeout 40s\n"
        "  log shot.ok\n"
        "}\n"
    )
    let = module.recipes["main"].body[0]
    assert set(let.expr.args) == {"at", "to", "timeout"}
    assert let.expr.args["timeout"].value == Quantity(40, "time")


def test_serve_label_is_optional():
    module = parse('recipe main() { serve "latte" }')
    assert module.recipes["main"].body[0].args["_0"].value == "latte"


def test_unterminated_block_reports_line():
    with pytest.raises(ParseError, match="unterminated block"):
        parse("recipe main() {\n log \"x\"\n")


def test_missing_brace_is_reported():
    with pytest.raises(ParseError, match="expected '\\{'"):
        parse("recipe main() log 1")


def test_duplicate_recipe_is_rejected():
    with pytest.raises(ParseError, match="duplicate recipe"):
        parse("recipe a() { } recipe a() { }")


def test_only_declarations_at_top_level():
    with pytest.raises(ParseError, match="only `machine`"):
        parse("log 1\nrecipe a() { }")


def test_machine_settings_end_with_newline():
    with pytest.raises(ParseError, match="unexpected"):
        parse("machine M { boiler: 93C ambient: 21C }\nrecipe a() { }\n")
