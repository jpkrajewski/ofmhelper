# Copyright (C) 2026 jpkrajewski

import libcst as cst
from codemods.comprehension import ComprehensionCodemod


def rewritten(source: str) -> str:
    return ComprehensionCodemod().transform(cst.parse_module(source)).code


def test_a_list_comprehension_assigned_to_a_name_becomes_a_typed_loop():
    source = (
        "def f(rows):\n    names = [row.name for row in rows if row.active]\n    "
        "return names\n"
    )
    assert rewritten(source) == (
        "def f(rows):\n"
        "    names = []\n"
        "    for row in rows:\n"
        "        if row.active:\n"
        "            names.append(row.name)\n"
        "    return names\n"
    )


def test_a_dict_comprehension_becomes_item_assignments():
    source = (
        "def f(rows):\n    index = {row.id: row for row in rows}\n    return index\n"
    )
    assert "index = {}" in rewritten(source)
    assert "index[row.id] = row" in rewritten(source)


def test_a_set_comprehension_becomes_add_calls():
    source = "def f(rows):\n    seen = {row.id for row in rows}\n    return seen\n"
    assert "seen = set()" in rewritten(source)
    assert "seen.add(row.id)" in rewritten(source)


def test_an_annotated_assignment_keeps_its_annotation():
    source = (
        "def f(rows):\n"
        "    names: list[str] = [row.name for row in rows]\n"
        "    return names\n"
    )
    assert "names: list[str] = []" in rewritten(source)


def test_a_comprehension_in_a_return_is_hoisted_into_a_named_accumulator():
    source = "def f(rows):\n    return [row.name for row in rows]\n"
    assert rewritten(source) == (
        "def f(rows):\n"
        "    names = []\n"
        "    for row in rows:\n"
        "        names.append(row.name)\n"
        "    return names\n"
    )


def test_a_returned_comprehension_takes_the_return_annotation():
    source = "def f(rows) -> list[str | None]:\n    return [row.name for row in rows]\n"
    assert "names: list[str | None] = []" in rewritten(source)


def test_a_flattening_copy_becomes_extend():
    source = (
        "def f(groups):\n"
        "    items = [item for group in groups for item in group.items]\n"
        "    return items\n"
    )
    assert "items.extend(group.items)" in rewritten(source)


def test_a_short_loop_variable_is_named_after_the_collection():
    source = (
        "def f(accounts):\n    names = [a.name for a in accounts]\n    return names\n"
    )
    result = rewritten(source)
    assert "for account in accounts:" in result
    assert "names.append(account.name)" in result


def test_an_unpacking_element_becomes_extend():
    source = (
        "def f(groups):\n    items = [*group for group in groups]\n    return items\n"
    )
    assert "items.extend(group)" in rewritten(source)


def test_a_generator_inside_any_stays():
    source = "def f(rows):\n    return any(row.ok for row in rows)\n"
    assert rewritten(source) == source


def test_a_list_comprehension_inside_join_stays():
    source = "def f(rows):\n    return ','.join([row.name for row in rows])\n"
    assert rewritten(source) == source


def test_a_loop_variable_that_the_function_already_uses_is_renamed():
    source = (
        "def f(rows, row):\n    names = [row.name for row in rows]\n    return "
        "names, row\n"
    )
    result = rewritten(source)
    assert "for each_row in rows" in result
    assert "names.append(each_row.name)" in result


def test_a_comprehension_behind_a_short_circuit_is_left():
    source = "def f(rows):\n    return rows and [row for row in rows]\n"
    assert rewritten(source) == source


def test_a_nested_comprehension_is_unrolled_in_two_passes():
    source = (
        "def f(groups):\n    return [[item for item in group] for group in groups]\n"
    )
    result = rewritten(source)
    assert "[" not in result.replace("= []", "")


def test_renaming_a_loop_variable_keeps_keyword_argument_names():
    source = (
        "def f(rows, row):\n"
        "    stats = [Stat(row=row.value, other=row) for row in rows]\n"
        "    return stats, row\n"
    )
    result = rewritten(source)
    assert "Stat(row=each_row.value, other=each_row)" in result


def test_a_second_run_changes_nothing():
    source = "def f(rows):\n    return [row.name for row in rows]\n"
    once = rewritten(source)
    assert rewritten(once) == once
