# Copyright (C) 2026 jpkrajewski

import sys
from typing import override
lazy from pathlib import Path

import libcst as cst
from libcst.metadata import MetadataWrapper, PositionProvider

from codemods.runner import Codemod, main

LIMIT = 88
TRIPLE_QUOTE = 3
PASSES = 4


def code(node: cst.CSTNode) -> str:
    return cst.Module([]).code_for_node(node)


def split_at(text: str, budget: int) -> int | None:
    best: int | None = None
    for index, character in enumerate(text):
        if index + 1 > budget:
            break
        breaks_here = character == " " or text[index - 1 : index + 1] == "\\n"
        if breaks_here and index + 1 < len(text):
            best = index + 1
    if best is None and 0 < budget < len(text) and "\\" not in text[:budget]:
        best = budget
    return best


def static_or_formatted(
    node: cst.FormattedString,
) -> cst.FormattedString | cst.SimpleString:
    if not all(isinstance(part, cst.FormattedStringText) for part in node.parts):
        return node
    text = "".join(code(part) for part in node.parts)
    text = text.replace("{{", "{").replace("}}", "}")
    prefix = (
        node.start[: node.start.lower().index("f")]
        + node.start[node.start.lower().index("f") + 1 :]
    )
    return cst.SimpleString(f"{prefix}{text}{node.end}")


class Wrapper(cst.CSTTransformer):
    METADATA_DEPENDENCIES = (PositionProvider,)

    def __init__(self, lines: list[str]) -> None:
        super().__init__()
        self._lines = lines
        self._lefts: set[int] = set()

    @override
    def visit_ConcatenatedString(self, node: cst.ConcatenatedString) -> None:
        self._lefts.add(id(node.left))

    def _budget(self, node: cst.CSTNode, opening: str) -> int | None:
        if id(node) in self._lefts:
            return None
        position = self.get_metadata(PositionProvider, node)
        if position.start.line != position.end.line:
            return None
        line = self._lines[position.start.line - 1]
        if len(line) <= LIMIT:
            return None
        return LIMIT - position.start.column - len(opening) - 2

    @override
    def leave_SimpleString(
        self,
        original_node: cst.SimpleString,
        updated_node: cst.SimpleString,
    ) -> cst.BaseExpression:
        opening = updated_node.prefix + updated_node.quote
        if (
            len(updated_node.quote) == TRIPLE_QUOTE
            or "b" in updated_node.prefix.lower()
        ):
            return updated_node
        budget = self._budget(original_node, opening)
        if budget is None:
            return updated_node
        body = updated_node.raw_value
        cut = split_at(body, budget)
        if cut is None:
            return updated_node
        quote = updated_node.quote
        bare = updated_node.with_changes(lpar=[], rpar=[])
        left = bare.with_changes(value=f"{opening}{body[:cut]}{quote}")
        right = bare.with_changes(value=f"{opening}{body[cut:]}{quote}")
        return cst.ConcatenatedString(
            left=left,
            right=right,
            lpar=updated_node.lpar,
            rpar=updated_node.rpar,
            whitespace_between=cst.SimpleWhitespace(" "),
        )

    @override
    def leave_FormattedString(
        self,
        original_node: cst.FormattedString,
        updated_node: cst.FormattedString,
    ) -> cst.BaseExpression:
        if len(updated_node.end) == TRIPLE_QUOTE:
            return updated_node
        budget = self._budget(original_node, updated_node.start)
        if budget is None:
            return updated_node
        used = 0
        choice: tuple[int, int] | None = None
        for index, part in enumerate(updated_node.parts):
            if isinstance(part, cst.FormattedStringText):
                cut = split_at(part.value, budget - used)
                if cut is not None:
                    choice = (index, cut)
            used += len(code(part))
            if used > budget:
                break
        if choice is None:
            return updated_node
        index, cut = choice
        part = updated_node.parts[index]
        if not isinstance(part, cst.FormattedStringText):
            return updated_node
        first = [*updated_node.parts[:index], part.with_changes(value=part.value[:cut])]
        second = [
            part.with_changes(value=part.value[cut:]),
            *updated_node.parts[index + 1 :],
        ]
        bare = updated_node.with_changes(lpar=[], rpar=[])
        return cst.ConcatenatedString(
            left=static_or_formatted(bare.with_changes(parts=first)),
            right=static_or_formatted(bare.with_changes(parts=second)),
            lpar=updated_node.lpar,
            rpar=updated_node.rpar,
            whitespace_between=cst.SimpleWhitespace(" "),
        )


class WrapStringsCodemod(Codemod):
    @override
    def prepare(self, roots: list[Path], excluded: tuple[str, ...]) -> None:
        return None

    @override
    def transform(self, module: cst.Module) -> cst.Module:
        current = module
        for _ in range(PASSES):
            lines = current.code.split("\n")
            wrapper = MetadataWrapper(current, unsafe_skip_copy=True)
            rewritten = wrapper.visit(Wrapper(lines))
            if rewritten.code == current.code:
                break
            current = rewritten
        return current


if __name__ == "__main__":
    main(WrapStringsCodemod(), sys.argv[1:])
