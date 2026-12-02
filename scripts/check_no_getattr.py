# Copyright (C) 2026 jpkrajewski

import ast
import sys
from pathlib import Path

ROOTS = ("src", "tests", "scripts", "alembic", ".claude")
SKIPPED = ("tests/fixtures/",)
BANNED = frozenset({"getattr", "attrgetter", "__getattribute__", "getattr_static"})
VARS_CALL = "vars"
DUNDER_DICT = "__dict__"
WRITERS = frozenset({"setattr", "delattr"})
DUNDER_WRITERS = frozenset({"__setattr__", "__delattr__"})
WRITERS_ALLOWED_IN = ("tests/",)
FOUND = (
    "{spot}: {name} is banned (owner 2026-11-22): read the typed field, "
    "validate the object with from_attributes=True, dump the model, "
    "or look the name up in a mapping"
)
WRITE_FOUND = (
    "{spot}: {name} is banned outside tests/ (owner 2026-12-01: 'add setattr/delattr "
    "ban in repo. tests can use'): a field written or removed through a string name.\n"
    "Why: the type checker cannot follow a name in a string, a renamed field "
    "breaks only at run time, and the reader cannot see which field changes.\n"
    "Typed-language standard: no reflection; Java/C#/Rust assign the typed field "
    "or call one intention method per change.\n"
    "Do instead: assign the field by name (row.status = change.status), or one "
    "method per change.\n"
    "Bad:  for name, value in fields.items(): setattr(row, name, value)\n"
    "Good: row.status = change.status  /  row.note = change.note"
)


def writer_name(node: ast.AST) -> str | None:
    match node:
        case ast.Name(id=name) | ast.alias(name=name) if name in WRITERS:
            return name
        case ast.Attribute(value=ast.Name(id="builtins"), attr=name) if name in WRITERS:
            return name
        case (
            ast.Attribute(attr=name)
            | ast.FunctionDef(name=name)
            | ast.AsyncFunctionDef(name=name)
        ) if name in DUNDER_WRITERS:
            return name
    return None


def namespace_reader(node: ast.AST) -> str | None:
    match node:
        case ast.Call(func=ast.Name(id=name)) if name == VARS_CALL:
            return name
        case ast.Call(
            func=ast.Attribute(value=ast.Name(id="builtins"), attr=name),
        ) if name == VARS_CALL:
            return name
        case ast.Attribute(attr=name) if name == DUNDER_DICT:
            return name
    return None


def banned_spots(relative: str, source: str) -> list[str]:
    if relative.startswith(SKIPPED):
        return []
    found = []
    for node in ast.walk(ast.parse(source)):
        match node:
            case (
                ast.Name(id=name)
                | ast.Attribute(attr=name)
                | ast.alias(name=name)
                | ast.FunctionDef(name=name)
                | ast.AsyncFunctionDef(name=name)
                | ast.arg(arg=name)
                | ast.keyword(arg=name)
            ) if name in BANNED:
                found.append((node.lineno, name))
        read = namespace_reader(node)
        if read is not None:
            found.append((node.lineno, read))
        written = writer_name(node)
        if written is not None and not relative.startswith(WRITERS_ALLOWED_IN):
            found.append((node.lineno, written))
    spots: list[str] = []
    for line, name in sorted(found):
        message = WRITE_FOUND if name in WRITERS | DUNDER_WRITERS else FOUND
        spots.append(message.format(spot=f"{relative}:{line}", name=name))
    return spots


def every_file(root: Path) -> list[str]:
    return [
        path.relative_to(root).as_posix()
        for top in ROOTS
        for path in sorted((root / top).rglob("*.py"))
        if "__pycache__" not in path.parts
    ]


def problems(root: Path, relatives: list[str]) -> list[str]:
    found = []
    for relative in relatives:
        path = root / relative
        if path.suffix != ".py" or not path.is_file():
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        try:
            found += banned_spots(relative.replace("\\", "/"), text)
        except SyntaxError as error:
            found.append(
                f"{relative}:{error.lineno}: does not parse, so it was not checked",
            )
    return found


def main(arguments: list[str]) -> int:
    root = Path.cwd()
    found = problems(root, arguments or every_file(root))
    for spot in found:
        print(spot)
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
