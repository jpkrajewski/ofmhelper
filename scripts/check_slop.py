# Copyright (C) 2026 jpkrajewski

import ast
import re
import sys
from pathlib import Path

CHECKED = "src/"
MIN_FIELDS = 4
HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))?")
HAND_MAPPED = (
    "{spot}: hand-mapped-object: an object is copied field by field from another "
    "({fields}=...): a new column is silently dropped, a renamed one breaks only "
    "at run time.\n"
    "Why: the mapping is the framework's job; hand mappers are the duplication "
    "BRAIN 2026-11-22 calls bloat that mirrors a lower layer.\n"
    "Typed-language standard: generated mappers (MapStruct in Java, AutoMapper in "
    "C#, Rust From impls) checked at compile time.\n"
    "Do instead: Model.model_validate(row, from_attributes=True), with "
    "Field(validation_alias=...) for a renamed column.\n"
    "Bad:  return Device(id=row.id, name=row.name, model=row.model, "
    "serial=row.serial)\n"
    "Good: return Device.model_validate(row, from_attributes=True)"
)
NOT_PARSED = "{spot}: does not parse, so it was not checked"
TELEMETRY_CALLS = frozenset(
    (
        "logfire.span",
        "logfire.info",
        "logfire.warn",
        "logfire.error",
        "logfire.exception",
    ),
)
TELEMETRY_METHODS = frozenset(("set_attribute", "set_attributes"))


def is_telemetry(call: ast.Call) -> bool:
    match call.func:
        case ast.Attribute(attr=method) if method in TELEMETRY_METHODS:
            return True
    return ast.unparse(call.func) in TELEMETRY_CALLS


def added_lines(diff: str) -> dict[str, set[int]]:
    added: dict[str, set[int]] = {}
    path = ""
    for text in diff.splitlines():
        if text.startswith("+++ "):
            path = text.removeprefix("+++ ").removeprefix("b/")
            continue
        hunk = HUNK.match(text)
        if hunk is None or not path.startswith(CHECKED) or not path.endswith(".py"):
            continue
        first = int(hunk[1])
        count = 1 if hunk[2] is None else int(hunk[2])
        added.setdefault(path, set()).update(range(first, first + count))
    return added


def copied_fields(call: ast.Call) -> list[str]:
    by_source: dict[str, list[str]] = {}
    for keyword in call.keywords:
        match keyword.value:
            case ast.Attribute(value=source, attr=field) if field == keyword.arg:
                by_source.setdefault(ast.unparse(source), []).append(field)
    longest: list[str] = []
    for fields in by_source.values():
        if len(fields) > len(longest):
            longest = fields
    return longest


def hand_mappers(relative: str, source: str, lines: set[int]) -> list[str]:
    found: list[str] = []
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.Call) or is_telemetry(node):
            continue
        fields = copied_fields(node)
        end = node.end_lineno or node.lineno
        touched = lines.intersection(range(node.lineno, end + 1))
        if len(fields) >= MIN_FIELDS and touched:
            spot = f"{relative}:{node.lineno}"
            found.append(HAND_MAPPED.format(spot=spot, fields="=..., ".join(fields)))
    return found


def new_slop(root: Path, diff: str) -> list[str]:
    found: list[str] = []
    for relative, lines in sorted(added_lines(diff).items()):
        path = root / relative
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        try:
            found += hand_mappers(relative, text, lines)
        except SyntaxError as error:
            found.append(NOT_PARSED.format(spot=f"{relative}:{error.lineno}"))
    return found


def main() -> int:
    found = new_slop(Path.cwd(), sys.stdin.read())
    for spot in found:
        print(spot)
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
