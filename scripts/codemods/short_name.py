# Copyright (C) 2026 jpkrajewski

import builtins
import keyword
import re
import sys
from collections import Counter
from typing import override
lazy from pathlib import Path

import libcst as cst
from libcst.metadata import (
    Assignment,
    ClassScope,
    ComprehensionScope,
    FunctionScope,
    GlobalScope,
    MetadataWrapper,
    Scope,
    ScopeProvider,
)

from codemods.runner import Codemod, main

SHORT_NAME = re.compile(r"^(?!_$)(?!id$)[a-z][a-z0-9]?$")
VERB_PREFIXES = (
    "get_",
    "make_",
    "build_",
    "load_",
    "parse_",
    "read_",
    "find_",
    "fetch_",
    "create_",
    "compute_",
    "new_",
    "resolve_",
)
GENERIC_METHODS = frozenset(
    {
        "get",
        "pop",
        "copy",
        "strip",
        "lower",
        "upper",
        "format",
        "join",
        "first",
        "one",
        "scalar",
    },
)
WRAPPING_CALLS = frozenset(
    {"sorted", "reversed", "list", "set", "tuple", "iter", "frozenset"},
)
MAPPING_VIEWS = frozenset({"values", "items"})
SPLIT_ELEMENTS = {"splitlines": "line", "split": "part"}
MIN_NAME = 3
MIN_IES_PLURAL = 5
FORBIDDEN = frozenset(dir(builtins)) | frozenset(keyword.kwlist)
CAMEL_BOUNDARY = re.compile(r"(?<!^)(?=[A-Z])")


class NameCounter(cst.CSTVisitor):
    def __init__(self) -> None:
        self.counts: Counter[str] = Counter()
        self._labels: set[int] = set()

    @override
    def visit_Attribute(self, node: cst.Attribute) -> None:
        self._labels.add(id(node.attr))

    @override
    def visit_Arg(self, node: cst.Arg) -> None:
        if node.keyword is not None:
            self._labels.add(id(node.keyword))

    @override
    def visit_Name(self, node: cst.Name) -> None:
        if id(node) not in self._labels:
            self.counts[node.value] += 1


class Sites(cst.CSTVisitor):
    def __init__(self) -> None:
        self.assigned: dict[int, cst.BaseExpression] = {}
        self.looped: dict[int, cst.BaseExpression] = {}
        self.lambdas: dict[int, cst.Call] = {}
        self.declared: set[str] = set()

    @override
    def visit_Assign(self, node: cst.Assign) -> None:
        for target in node.targets:
            if isinstance(target.target, cst.Name):
                self.assigned[id(target.target)] = node.value

    @override
    def visit_For(self, node: cst.For) -> None:
        if isinstance(node.target, cst.Name):
            self.looped[id(node.target)] = node.iter

    @override
    def visit_Call(self, node: cst.Call) -> None:
        for argument in node.args:
            if isinstance(argument.value, cst.Lambda):
                self.lambdas[id(argument.value)] = node

    @override
    def visit_Global(self, node: cst.Global) -> None:
        for item in node.names:
            self.declared.add(item.name.value)

    @override
    def visit_Nonlocal(self, node: cst.Nonlocal) -> None:
        for item in node.names:
            self.declared.add(item.name.value)


def singular(name: str) -> str | None:
    if name.endswith("ies") and len(name) >= MIN_IES_PLURAL:
        base = f"{name[:-3]}y"
    elif name.endswith("sses"):
        base = name[:-2]
    elif name.endswith("s") and not name.endswith("ss"):
        base = name[:-1]
    else:
        return None
    if len(base) < MIN_NAME or base in FORBIDDEN:
        return None
    return base


def snake(name: str) -> str:
    return CAMEL_BOUNDARY.sub("_", name).lower()


def stripped_verb(name: str) -> str:
    for prefix in VERB_PREFIXES:
        if name.startswith(prefix) and len(name) > len(prefix):
            return name[len(prefix) :]
    return name


def collection_name(expression: cst.BaseExpression) -> str | None:
    if isinstance(expression, cst.Name):
        return expression.value
    if isinstance(expression, cst.Attribute):
        return expression.attr.value
    if isinstance(expression, cst.Subscript):
        return collection_name(expression.value)
    return None


def call_element_name(call: cst.Call) -> str | None:
    function = call.func
    if isinstance(function, cst.Name):
        if function.value == "range":
            return "index"
        if function.value in WRAPPING_CALLS and call.args:
            return element_name(call.args[0].value)
        return None
    if isinstance(function, cst.Attribute):
        if function.attr.value in MAPPING_VIEWS:
            return element_name(function.value)
        return SPLIT_ELEMENTS.get(function.attr.value)
    return None


def element_name(iterable: cst.BaseExpression) -> str | None:
    if isinstance(iterable, cst.Call):
        return call_element_name(iterable)
    name = collection_name(iterable)
    if name is None or len(name) < MIN_NAME:
        return None
    lowered = name.lstrip("_").lower()
    return singular(lowered) or f"{lowered}_item"


def called_name(name: str) -> str | None:
    base = snake(stripped_verb(name)).lstrip("_")
    if len(base) < MIN_NAME or base in FORBIDDEN:
        return None
    return base


def subscript_name(value: cst.Subscript) -> str | None:
    key = value.slice[0].slice if value.slice else None
    if isinstance(key, cst.Index) and isinstance(key.value, cst.SimpleString):
        text = key.value.evaluated_value
        if isinstance(text, str) and text.isidentifier():
            return text
    return collection_name(value.value)


def call_value_name(call: cst.Call) -> str | None:
    function = call.func
    if isinstance(function, cst.Name):
        return called_name(function.value)
    if isinstance(function, cst.Attribute):
        if function.attr.value in GENERIC_METHODS:
            return collection_name(function.value)
        return called_name(function.attr.value)
    return None


def value_name(value: cst.BaseExpression) -> str | None:
    if isinstance(value, cst.Await):
        return value_name(value.expression)
    if isinstance(value, cst.Call):
        return call_value_name(value)
    if isinstance(value, cst.Attribute):
        return value.attr.value
    if isinstance(value, cst.Subscript):
        return subscript_name(value)
    if isinstance(value, cst.Name):
        return value.value
    return None


def lambda_name(call: cst.Call) -> str | None:
    function = call.func
    if isinstance(function, cst.Attribute) and function.attr.value == "sort":
        return element_name(function.value)
    for argument in call.args:
        if argument.keyword is None and not isinstance(argument.value, cst.Lambda):
            return element_name(argument.value)
    return None


class Renamer(cst.CSTTransformer):
    def __init__(self, renames: dict[int, str]) -> None:
        self._renames = renames

    @override
    def leave_Name(self, original_node: cst.Name, updated_node: cst.Name) -> cst.Name:
        renamed = self._renames.get(id(original_node))
        if renamed is None:
            return updated_node
        return updated_node.with_changes(value=renamed)


def scope_node(scope: Scope) -> cst.CSTNode | None:
    if isinstance(scope, FunctionScope | ClassScope | ComprehensionScope):
        return scope.node
    return None


class Analysis:
    def __init__(self, module: cst.Module) -> None:
        self._sites = Sites()
        module.visit(self._sites)
        scopes = MetadataWrapper(module, unsafe_skip_copy=True).resolve(ScopeProvider)
        self._scopes: list[Scope] = list(dict.fromkeys(scopes.values()))
        self._global_names = FORBIDDEN | self._module_level_names()
        self.renames: dict[int, str] = {}
        self.left: list[str] = []

    def _module_level_names(self) -> set[str]:
        names: set[str] = set()
        for scope in self._scopes:
            if isinstance(scope, GlobalScope):
                for assignment in scope.assignments:
                    names.add(assignment.name)
        return names

    def _enclosing_function_names(self, scope: Scope) -> Counter[str]:
        outermost = scope
        while (
            not isinstance(outermost.parent, GlobalScope)
            and outermost.parent is not outermost
        ):
            outermost = outermost.parent
        counter = NameCounter()
        node = scope_node(outermost)
        if node is not None:
            node.visit(counter)
        return counter.counts

    def run(self) -> None:
        for scope in self._scopes:
            if isinstance(scope, FunctionScope):
                self._scope(scope)

    def _scope(self, scope: FunctionScope) -> None:
        used = self._enclosing_function_names(scope)
        by_name: dict[str, list[Assignment]] = {}
        for assignment in scope.assignments:
            if isinstance(assignment, Assignment) and SHORT_NAME.match(assignment.name):
                by_name.setdefault(assignment.name, []).append(assignment)
        for name, assignments in by_name.items():
            self._rename(scope, name, assignments, used)

    def _flagged(self, scope: FunctionScope, assignment: Assignment) -> bool:
        node = assignment.node
        if isinstance(node, cst.Name):
            return id(node) in self._sites.assigned or id(node) in self._sites.looped
        return isinstance(node, cst.Param) and isinstance(scope.node, cst.Lambda)

    def _candidate(self, scope: FunctionScope, assignment: Assignment) -> str | None:
        node = assignment.node
        if isinstance(node, cst.Name) and id(node) in self._sites.assigned:
            return value_name(self._sites.assigned[id(node)])
        if isinstance(node, cst.Name):
            return element_name(self._sites.looped[id(node)])
        call = self._sites.lambdas.get(id(scope.node))
        if call is None:
            return None
        return lambda_name(call)

    def _free(self, chosen: str, used: Counter[str]) -> str | None:
        for name in (chosen, f"{chosen}_item", f"current_{chosen}"):
            if name not in used and name not in self._global_names:
                return name
        return None

    def _rename(
        self,
        scope: FunctionScope,
        name: str,
        assignments: list[Assignment],
        used: Counter[str],
    ) -> None:
        is_lambda = isinstance(scope.node, cst.Lambda)
        if name in self._sites.declared:
            return
        if not is_lambda and any(
            isinstance(item.node, cst.Param) for item in assignments
        ):
            return
        flagged = [item for item in assignments if self._flagged(scope, item)]
        if not flagged:
            return
        chosen: str | None = None
        for item in flagged:
            chosen = self._candidate(scope, item)
            if chosen is not None:
                break
        if chosen is not None:
            chosen = self._free(chosen, used)
        if chosen is None:
            self.left.append(name)
            return
        used[chosen] += 1
        for item in assignments:
            node = item.node
            self.renames[id(node.name if isinstance(node, cst.Param) else node)] = (
                chosen
            )
            for access in item.references:
                self.renames[id(access.node)] = chosen


class ShortNameCodemod(Codemod):
    def __init__(self) -> None:
        self._left: list[str] = []

    @override
    def prepare(self, roots: list[Path], excluded: tuple[str, ...]) -> None:
        return None

    @override
    def transform(self, module: cst.Module) -> cst.Module:
        analysis = Analysis(module)
        analysis.run()
        for name in analysis.left:
            self._left.append(f"{self.path}: {name}")
        if not analysis.renames:
            return module
        return module.visit(Renamer(analysis.renames))

    @override
    def skipped(self) -> list[str]:
        return self._left


if __name__ == "__main__":
    main(ShortNameCodemod(), sys.argv[1:])
