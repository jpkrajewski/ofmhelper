# Copyright (C) 2026 jpkrajewski

import libcst as cst
from codemods.short_name import ShortNameCodemod


def rewritten(source: str) -> str:
    return ShortNameCodemod().transform(cst.parse_module(source)).code


def test_a_loop_variable_is_named_after_the_singular_of_the_collection():
    source = "def f(accounts):\n    for a in accounts:\n        print(a)\n"
    assert (
        rewritten(source)
        == "def f(accounts):\n    for account in accounts:\n        print(account)\n"
    )


def test_an_assigned_name_is_named_after_the_called_function():
    source = "def f():\n    s = get_settings()\n    return s.value\n"
    assert (
        rewritten(source)
        == "def f():\n    settings = get_settings()\n    return settings.value\n"
    )


def test_a_class_instance_is_named_in_snake_case():
    source = "def f():\n    s = JobStatus()\n    return s\n"
    assert "job_status = JobStatus()" in rewritten(source)


def test_a_public_function_parameter_is_never_renamed():
    source = "def f(a):\n    return a\n"
    assert rewritten(source) == source


def test_a_name_with_no_derivable_meaning_is_left_and_listed():
    source = "def f():\n    n = 0\n    return n\n"
    codemod = ShortNameCodemod()
    assert codemod.transform(cst.parse_module(source)).code == source
    assert codemod.skipped() == [": n"]


def test_a_name_that_collides_with_a_used_name_takes_the_item_suffix():
    source = (
        "def f(accounts, account):\n    for a in accounts:\n        print(a, account)\n"
    )
    assert "for account_item in accounts" in rewritten(source)


def test_a_lambda_parameter_is_named_after_the_collection_it_runs_over():
    source = "def f(accounts):\n    return sorted(accounts, key=lambda a: a.name)\n"
    assert "key=lambda account: account.name" in rewritten(source)


def test_an_attribute_with_the_same_name_is_not_renamed():
    source = "def f(accounts):\n    for a in accounts:\n        print(a.a)\n"
    assert "account.a" in rewritten(source)


def test_the_name_is_renamed_in_nested_functions_that_use_it():
    source = (
        "def f(accounts):\n"
        "    for a in accounts:\n"
        "        def show():\n"
        "            return a\n"
        "        show()\n"
    )
    assert "return account" in rewritten(source)
