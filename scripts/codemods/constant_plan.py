# Copyright (C) 2026 jpkrajewski

import re
from typing import override
lazy from pathlib import Path

import libcst as cst
from pydantic import BaseModel, ConfigDict

from codemods.constants_file import MODEL_ATTRIBUTES, Field, Target
from codemods.literals import annotation_of

UPPER = re.compile(r"^_?[A-Z][A-Z0-9_]*$")
PLAIN_ANNOTATIONS = frozenset(
    {
        "int",
        "float",
        "str",
        "bool",
        "bytes",
        "tuple",
        "frozenset",
        "set",
        "list",
        "dict",
    },
)


def code(node: cst.CSTNode) -> str:
    return cst.Module([]).code_for_node(node)


def dotted_of(path: Path) -> str:
    parts = list(path.with_suffix("").parts)
    if "src" in parts:
        parts = parts[parts.index("src") + 1 :]
    if parts and parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


def import_source(
    node: cst.ImportFrom | cst.LazyImportFrom,
    current: str,
    *,
    is_package: bool,
) -> str:
    base = code(node.module) if node.module is not None else ""
    level = len(node.relative)
    if level == 0:
        return base
    parts = current.split(".")
    if not is_package:
        parts = parts[:-1]
    parts = parts[: len(parts) - (level - 1)]
    if base:
        parts.append(base)
    return ".".join(parts)


def field_name(name: str) -> str:
    return name.lstrip("_").lower()


class Constant(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    field: Field
    module: str
    target: Target
    uses: frozenset[str]


class ImportFroms(cst.CSTVisitor):
    def __init__(self) -> None:
        self.found: list[cst.ImportFrom | cst.LazyImportFrom] = []

    @override
    def visit_LazyImportFrom(self, node: cst.LazyImportFrom) -> None:
        self.found.append(node)

    @override
    def visit_ImportFrom(self, node: cst.ImportFrom) -> None:
        self.found.append(node)


class Mentions(cst.CSTVisitor):
    def __init__(self) -> None:
        self.receivers: set[tuple[str, str]] = set()
        self.strings: set[str] = set()
        self.rebound: set[str] = set()
        self.names: set[str] = set()

    @override
    def visit_Attribute(self, node: cst.Attribute) -> None:
        if isinstance(node.value, cst.Name | cst.Attribute):
            self.receivers.add((code(node.value), node.attr.value))

    @override
    def visit_SimpleString(self, node: cst.SimpleString) -> None:
        text = node.evaluated_value
        if isinstance(text, str):
            self.strings.add(text.rsplit(".", 1)[-1])

    @override
    def visit_Global(self, node: cst.Global) -> None:
        for item in node.names:
            self.rebound.add(item.name.value)

    @override
    def visit_Name(self, node: cst.Name) -> None:
        self.names.add(node.value)


class PlainImports(cst.CSTVisitor):
    def __init__(self) -> None:
        self.found: list[cst.Import] = []

    @override
    def visit_Import(self, node: cst.Import) -> None:
        self.found.append(node)


def module_aliases(
    module: cst.Module,
    current: str,
    *,
    is_package: bool,
) -> dict[str, str]:
    aliases: dict[str, str] = {}
    froms = ImportFroms()
    module.visit(froms)
    for statement in froms.found:
        if isinstance(statement.names, cst.ImportStar):
            continue
        source = import_source(statement, current, is_package=is_package)
        for alias in statement.names:
            bound = alias.asname.name if alias.asname else alias.name
            aliases[code(bound)] = f"{source}.{code(alias.name)}"
    plain = PlainImports()
    module.visit(plain)
    for statement in plain.found:
        if isinstance(statement.names, cst.ImportStar):
            continue
        for alias in statement.names:
            if alias.asname is not None:
                aliases[code(alias.asname.name)] = code(alias.name)
            else:
                aliases[code(alias.name)] = code(alias.name)
    return aliases


class LowerNames(cst.CSTTransformer):
    def __init__(self, mapping: dict[str, str]) -> None:
        self._mapping = mapping

    @override
    def leave_Name(self, original_node: cst.Name, updated_node: cst.Name) -> cst.Name:
        renamed = self._mapping.get(updated_node.value)
        if renamed is None:
            return updated_node
        return updated_node.with_changes(value=renamed)


def annotation_text(annotation: cst.Annotation) -> tuple[bool, str | None]:
    text = code(annotation.annotation)
    if text == "Final":
        return True, None
    if text.startswith("Final["):
        text = text[len("Final[") : -1]
    words = set(re.findall(r"[A-Za-z_]+", text))
    return words <= PLAIN_ANNOTATIONS, text


class Candidates:
    def __init__(self, module: cst.Module, path: Path) -> None:
        self._module = module
        self._path = path
        self.found: list[tuple[str, str, str, frozenset[str]]] = []
        self.refused: list[str] = []

    def collect(self) -> None:
        mentions = Mentions()
        self._module.visit(mentions)
        exported = self._exported()
        known: dict[str, str] = {}
        seen: set[str] = set()
        for statement in self._module.body:
            if (
                not isinstance(statement, cst.SimpleStatementLine)
                or len(statement.body) != 1
            ):
                continue
            parsed = self._parse(statement.body[0], known)
            if parsed is None:
                continue
            name, annotation, value, uses = parsed
            field = field_name(name)
            if name in seen or name in exported or name in mentions.rebound:
                self.found = [item for item in self.found if item[0] != name]
                self.refused.append(
                    f"{self._path}: {name} (exported, rebound or defined twice)",
                )
            elif field in MODEL_ATTRIBUTES or field.startswith("model_"):
                self.refused.append(
                    f"{self._path}: {name} (field name clashes with Pydantic's model)",
                )
            else:
                known[name] = annotation
                self.found.append((name, annotation, value, uses))
            seen.add(name)

    def _parse(
        self,
        small: cst.BaseSmallStatement,
        known: dict[str, str],
    ) -> tuple[str, str, str, frozenset[str]] | None:
        declared: str | None = None
        if isinstance(small, cst.Assign) and len(small.targets) == 1:
            target, value = small.targets[0].target, small.value
        elif isinstance(small, cst.AnnAssign) and small.value is not None:
            target, value = small.target, small.value
        else:
            return None
        if not isinstance(target, cst.Name) or not UPPER.match(target.value):
            return None
        if isinstance(small, cst.AnnAssign):
            supported, declared = annotation_text(small.annotation)
            if not supported:
                self.refused.append(
                    f"{self._path}: {target.value} (annotation needs imports)",
                )
                return None
        inferred = annotation_of(value, known)
        annotation = declared or inferred
        if annotation is None or inferred is None:
            self.refused.append(
                f"{self._path}: {target.value} (value is not a plain literal)",
            )
            return None
        mentions = Mentions()
        value.visit(mentions)
        lowered = value.visit(LowerNames({name: field_name(name) for name in known}))
        return (
            target.value,
            annotation,
            code(lowered),
            frozenset(mentions.names & set(known)),
        )

    def _exported(self) -> set[str]:
        names: set[str] = set()
        for statement in self._module.body:
            text = code(statement)
            if text.lstrip().startswith("__all__"):
                names |= set(re.findall(r"[\"']([A-Za-z_0-9]+)[\"']", text))
        return names
