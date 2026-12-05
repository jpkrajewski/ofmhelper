# Copyright (C) 2026 jpkrajewski

import libcst as cst
from codemods.wrap_strings import WrapStringsCodemod

LONG = "word " * 20


def rewritten(source: str) -> str:
    return WrapStringsCodemod().transform(cst.parse_module(source)).code


def test_a_long_plain_string_becomes_two_literals():
    source = f'message = "{LONG}"\n'
    result = rewritten(source)
    assert result != source
    assert '" "' in result


def test_a_long_f_string_is_split_outside_its_braces():
    source = f'message = f"{{value}} {LONG}"\n'
    result = rewritten(source)
    assert "{value}" in result
    assert result.count('"') == 4


def test_a_parenthesized_string_keeps_its_parentheses():
    source = f'message = ("{LONG}")\n'
    assert rewritten(source).startswith('message = ("')


def test_a_short_string_is_left():
    source = 'message = "short"\n'
    assert rewritten(source) == source


def test_the_pieces_join_to_the_same_text():
    source = f'message = "{LONG}"\n'
    module = cst.parse_module(rewritten(source))
    statement = module.body[0]
    assert isinstance(statement, cst.SimpleStatementLine)
    assign = statement.body[0]
    assert isinstance(assign, cst.Assign)
    value = assign.value
    assert isinstance(value, cst.ConcatenatedString)
    assert value.evaluated_value == LONG
