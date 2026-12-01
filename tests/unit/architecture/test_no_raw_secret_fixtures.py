# Copyright (C) 2026 jpkrajewski

import ast
from pathlib import Path

_TESTS = Path(__file__).resolve().parents[2]


def _is_fixture(function: ast.FunctionDef) -> bool:
    for decorator in function.decorator_list:
        target = decorator.func if isinstance(decorator, ast.Call) else decorator
        if isinstance(target, ast.Attribute) and target.attr == "fixture":
            return True
    return False


def _returns_a_revealed_secret(function: ast.FunctionDef) -> bool:
    for node in ast.walk(function):
        if not isinstance(node, ast.Return) or node.value is None:
            continue
        for inner in ast.walk(node.value):
            if isinstance(inner, ast.Attribute) and inner.attr == "get_secret_value":
                return True
    return False


def test_no_fixture_hands_a_test_a_revealed_secret():
    found: list[str] = []
    for path in sorted(_TESTS.rglob("*.py")):
        tree = ast.parse(path.read_text("utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.FunctionDef) or not _is_fixture(node):
                continue
            if _returns_a_revealed_secret(node):
                found.append(f"{path.relative_to(_TESTS)}:{node.lineno} {node.name}")
    assert found == [], (
        "a failing test prints its fixture arguments: return the SecretStr and "
        f"reveal it at the call: {found}"
    )
