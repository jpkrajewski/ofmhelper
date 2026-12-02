# Copyright (C) 2026 jpkrajewski

import re
import sys
from typing import override
lazy from pathlib import Path

import libcst as cst

from codemods.runner import Codemod, Run, main

ENUM_BASES = frozenset({"Enum", "StrEnum", "IntEnum", "Flag", "IntFlag", "ReprEnum"})
UPPER_NAME = re.compile(r"^[A-Z][A-Z0-9_]*$")
CAMEL_BOUNDARY = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")


def upper_name(member: str) -> str:
    return CAMEL_BOUNDARY.sub("_", member).upper()


def base_name(base: cst.Arg) -> str | None:
    value = base.value
    if isinstance(value, cst.Name):
        return value.value
    if isinstance(value, cst.Attribute):
        return value.attr.value
    return None


def lowercase_members(node: cst.ClassDef) -> dict[str, str]:
    members: dict[str, str] = {}
    for statement in node.body.body:
        if not isinstance(statement, cst.SimpleStatementLine):
            continue
        for small in statement.body:
            if not isinstance(small, cst.Assign):
                continue
            for target in small.targets:
                name = target.target
                if isinstance(name, cst.Name) and not name.value.startswith("_"):
                    members[name.value] = upper_name(name.value)
    return members


class Definitions(cst.CSTVisitor):
    def __init__(self, known: set[str]) -> None:
        self.known = known
        self.members: dict[str, dict[str, str]] = {}
        self.names: set[str] = set()

    @override
    def visit_ClassDef(self, node: cst.ClassDef) -> None:
        bases = {base_name(base) for base in node.bases}
        if not (bases & ENUM_BASES or bases & self.known):
            return
        self.names.add(node.name.value)
        wrong = {old: new for old, new in lowercase_members(node).items() if old != new}
        if wrong:
            self.members.setdefault(node.name.value, {}).update(wrong)


class Mentions(cst.CSTVisitor):
    def __init__(self, enums: set[str]) -> None:
        self._enums = enums
        self.found: set[str] = set()

    @override
    def visit_Name(self, node: cst.Name) -> None:
        if node.value in self._enums:
            self.found.add(node.value)


class MemberRenamer(cst.CSTTransformer):
    def __init__(self, members: dict[str, dict[str, str]]) -> None:
        self._members = members
        self._class: list[str] = []
        self._functions = 0

    @override
    def visit_FunctionDef(self, node: cst.FunctionDef) -> bool:
        self._functions += 1
        return True

    @override
    def leave_FunctionDef(
        self,
        original_node: cst.FunctionDef,
        updated_node: cst.FunctionDef,
    ) -> cst.BaseStatement:
        self._functions -= 1
        return updated_node

    @override
    def visit_ClassDef(self, node: cst.ClassDef) -> bool:
        self._class.append(node.name.value)
        return True

    @override
    def leave_ClassDef(
        self,
        original_node: cst.ClassDef,
        updated_node: cst.ClassDef,
    ) -> cst.BaseStatement:
        self._class.pop()
        return updated_node

    def _renamed(self, receiver: cst.BaseExpression, member: str) -> str | None:
        owner: str | None = None
        if isinstance(receiver, cst.Name):
            owner = receiver.value
        elif isinstance(receiver, cst.Attribute):
            owner = receiver.attr.value
        if owner is None:
            return None
        return self._members.get(owner, {}).get(member)

    @override
    def leave_Attribute(
        self,
        original_node: cst.Attribute,
        updated_node: cst.Attribute,
    ) -> cst.BaseExpression:
        renamed = self._renamed(updated_node.value, updated_node.attr.value)
        if renamed is None:
            return updated_node
        return updated_node.with_changes(
            attr=updated_node.attr.with_changes(value=renamed),
        )

    @override
    def leave_Subscript(
        self,
        original_node: cst.Subscript,
        updated_node: cst.Subscript,
    ) -> cst.BaseExpression:
        if len(updated_node.slice) != 1:
            return updated_node
        index = updated_node.slice[0].slice
        if not isinstance(index, cst.Index) or not isinstance(
            index.value,
            cst.SimpleString,
        ):
            return updated_node
        text = index.value.evaluated_value
        if not isinstance(text, str):
            return updated_node
        renamed = self._renamed(updated_node.value, text)
        if renamed is None:
            return updated_node
        quote = index.value.value[0]
        literal = index.value.with_changes(value=f"{quote}{renamed}{quote}")
        return updated_node.with_changes(
            slice=[
                updated_node.slice[0].with_changes(
                    slice=index.with_changes(value=literal),
                ),
            ],
        )

    @override
    def leave_Assign(
        self,
        original_node: cst.Assign,
        updated_node: cst.Assign,
    ) -> cst.BaseSmallStatement:
        if len(self._class) != 1 or self._functions:
            return updated_node
        members = self._members.get(self._class[0])
        if not members:
            return updated_node
        targets: list[cst.AssignTarget] = []
        for target in updated_node.targets:
            name = target.target
            if isinstance(name, cst.Name) and name.value in members:
                renamed = name.with_changes(value=members[name.value])
                targets.append(target.with_changes(target=renamed))
            else:
                targets.append(target)
        return updated_node.with_changes(targets=targets)


class EnumMemberCodemod(Codemod):
    text_suffixes = (".html",)

    def __init__(self) -> None:
        self._members: dict[str, dict[str, str]] = {}
        self._left: list[str] = []
        self._pattern: re.Pattern[str] | None = None

    @override
    def prepare(self, roots: list[Path], excluded: tuple[str, ...]) -> None:
        everything = Run(roots, ())
        known: set[str] = set()
        members: dict[str, dict[str, str]] = {}
        parsed: dict[Path, cst.Module] = {}
        for path in everything.files():
            try:
                parsed[path] = cst.parse_module(path.read_bytes().decode("utf-8"))
            except cst.ParserSyntaxError:
                continue
        for _ in range(4):
            before = len(known)
            for module in parsed.values():
                definitions = Definitions(known)
                module.visit(definitions)
                known |= definitions.names
                for name, mapping in definitions.members.items():
                    members.setdefault(name, {}).update(mapping)
            if len(known) == before:
                break
        deferred = self._deferred(parsed, members, excluded)
        for name in sorted(deferred):
            self._left.append(f"deferred to the excluded folders: {name}")
        self._members = {
            name: mapping for name, mapping in members.items() if name not in deferred
        }
        names = "|".join(sorted(self._members))
        if names:
            self._pattern = re.compile(rf"\b({names})\.([A-Za-z_][A-Za-z0-9_]*)")

    def _deferred(
        self,
        parsed: dict[Path, cst.Module],
        members: dict[str, dict[str, str]],
        excluded: tuple[str, ...],
    ) -> set[str]:
        deferred: set[str] = set()
        enums = set(members)
        for path, module in parsed.items():
            if not any(part in excluded for part in path.parts):
                continue
            mentions = Mentions(enums)
            module.visit(mentions)
            deferred |= mentions.found
        return deferred

    @override
    def transform(self, module: cst.Module) -> cst.Module:
        if not self._members:
            return module
        return module.visit(MemberRenamer(self._members))

    @override
    def transform_text(self, text: str) -> str:
        pattern = self._pattern
        if pattern is None:
            return text

        def replace(match: re.Match[str]) -> str:
            renamed = self._members[match.group(1)].get(match.group(2))
            if renamed is None:
                return match.group(0)
            return f"{match.group(1)}.{renamed}"

        return pattern.sub(replace, text)

    @override
    def skipped(self) -> list[str]:
        return self._left


if __name__ == "__main__":
    main(EnumMemberCodemod(), sys.argv[1:])
