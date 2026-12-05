# Copyright (C) 2026 jpkrajewski

from ofmhelpers.utils.json_strings import strings_in


def test_every_string_in_nested_lists_and_objects_comes_out_in_order():
    params = {"dir": "a", "files": ["b", {"path": "c", "size": 3}], "done": True}

    assert list(strings_in(params)) == ["a", "b", "c"]


def test_numbers_booleans_and_null_hold_no_text():
    assert list(strings_in([1, 2.5, False, None])) == []
