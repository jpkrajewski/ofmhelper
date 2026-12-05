# Copyright (C) 2026 jpkrajewski

import builtins
import keyword
import re
import sys
from collections import Counter
from typing import override
lazy from pathlib import Path

import libcst as cst

from codemods.runner import Codemod, main
from codemods.short_name import SHORT_NAME, element_name

COMPREHENSIONS = (cst.ListComp, cst.DictComp, cst.SetComp)
FOLDING_CALLS = frozenset({"any", "all", "sum", "min", "max"})
MAXIMUM_PASSES = 8
RETURN_PREFIXES = {cst.ListComp: "list[", cst.DictComp: "dict[", cst.SetComp: "set["}
INDENT = "    "
MIN_NAME = 3
CAMEL_BOUNDARY = re.compile(r"(?<!^)(?=[A-Z])")


def code(node: cst.CSTNode) -> str:
    return cst.Module([]).code_for_node(node)


def one_line(node: cst.CSTNode) -> str:
    text = code(node)
    if "\n" in text:
        return f"({text})"
    return text


def is_folding_call(node: cst.Call) -> bool:
    function = node.func
    if isinstance(function, cst.Name):
        return function.value in FOLDING_CALLS
    if isinstance(function, cst.Attribute):
        return function.attr.value == "join"
    return False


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


class Unsafe(cst.CSTVisitor):
    def __init__(self) -> None:
        self.found = False

    @override
    def visit_Await(self, node: cst.Await) -> None:
        self.found = True

    @override
    def visit_Yield(self, node: cst.Yield) -> None:
        self.found = True

    @override
    def visit_NamedExpr(self, node: cst.NamedExpr) -> None:
        self.found = True

    @override
    def visit_CompFor(self, node: cst.CompFor) -> None:
        if node.asynchronous is not None:
            self.found = True


class Renamer(cst.CSTTransformer):
    def __init__(self, mapping: dict[str, str]) -> None:
        self._mapping = mapping
        self._labels: set[int] = set()

    @override
    def visit_Attribute(self, node: cst.Attribute) -> bool:
        self._labels.add(id(node.attr))
        return True

    @override
    def visit_Arg(self, node: cst.Arg) -> bool:
        if node.keyword is not None:
            self._labels.add(id(node.keyword))
        return True

    @override
    def leave_Name(self, original_node: cst.Name, updated_node: cst.Name) -> cst.Name:
        renamed = self._mapping.get(updated_node.value)
        if renamed is None or id(original_node) in self._labels:
            return updated_node
        return updated_node.with_changes(value=renamed)


class Targets(cst.CSTVisitor):
    def __init__(self) -> None:
        self.names: list[str] = []
        self.iterables: dict[str, cst.BaseExpression] = {}

    @override
    def visit_CompFor(self, node: cst.CompFor) -> None:
        if isinstance(node.target, cst.Name):
            self.iterables[node.target.value] = node.iter

    @override
    def visit_CompFor_target(self, node: cst.CompFor) -> bool:
        counter = NameCounter()
        node.target.visit(counter)
        self.names.extend(counter.counts)
        return False


def clause_targets(comprehension: cst.BaseComp) -> list[str]:
    finder = Targets()
    comprehension.for_in.visit(finder)
    return finder.names


def plural(name: str) -> str:
    if len(name) < MIN_NAME:
        return "items"
    if name.endswith("s"):
        return f"{name}_list"
    return f"{name}s"


def element_base(element: cst.BaseExpression) -> str:
    if isinstance(element, cst.Name):
        return plural(element.value)
    if isinstance(element, cst.Attribute):
        return plural(element.attr.value)
    if isinstance(element, cst.Call) and isinstance(element.func, cst.Name):
        return plural(CAMEL_BOUNDARY.sub("_", element.func.value).lower())
    if isinstance(element, cst.Call) and isinstance(element.func, cst.Attribute):
        return f"{element.func.attr.value.lower()}_results"
    if isinstance(element, cst.Tuple):
        return "pairs"
    return "items"


def accumulator_base(comprehension: cst.BaseComp) -> str:
    if isinstance(comprehension, cst.DictComp):
        return "mapping"
    if isinstance(comprehension, cst.SetComp):
        return f"unique_{element_base(comprehension.elt)}"
    return element_base(comprehension.elt)


def unique_name(base: str, taken: set[str], used: Counter[str]) -> str:
    name = base
    number = 2
    while name in taken or name in used:
        name = f"{base}_{number}"
        number += 1
    used[name] += 1
    return name


def renamed_targets(comprehension: cst.BaseComp, used: Counter[str]) -> cst.BaseComp:
    inside = NameCounter()
    comprehension.visit(inside)
    renames: dict[str, str] = {}
    finder = Targets()
    comprehension.for_in.visit(finder)
    for target in finder.names:
        collides = used[target] > inside.counts[target]
        if not collides and not SHORT_NAME.match(target):
            continue
        iterable = finder.iterables.get(target)
        derived = element_name(iterable) if iterable is not None else None
        if derived is not None and derived not in used:
            renames[target] = unique_name(derived, set(), used)
        elif collides:
            renames[target] = unique_name(f"each_{target}", set(), used)
    if not renames:
        return comprehension
    first_iter = comprehension.for_in.iter
    renamed = cst.ensure_type(comprehension.visit(Renamer(renames)), cst.BaseComp)
    return renamed.with_changes(for_in=renamed.for_in.with_changes(iter=first_iter))


def last_clause(comprehension: cst.BaseComp) -> cst.CompFor:
    clause = comprehension.for_in
    while clause.inner_for_in is not None:
        clause = clause.inner_for_in
    return clause


def copies_last_loop_variable(comprehension: cst.BaseComp) -> bool:
    if not isinstance(comprehension, cst.ListComp):
        return False
    clause = last_clause(comprehension)
    return (
        not clause.ifs
        and isinstance(clause.target, cst.Name)
        and isinstance(comprehension.elt, cst.Name)
        and clause.target.value == comprehension.elt.value
    )


def loop_statements(
    comprehension: cst.BaseComp,
    accumulator: str,
    used: Counter[str],
    annotation: str | None,
) -> list[cst.BaseStatement]:
    comprehension = renamed_targets(comprehension, used)
    for target in clause_targets(comprehension):
        used[target] += 1
    if isinstance(comprehension, cst.ListComp) and isinstance(
        comprehension.elt,
        cst.StarredElement,
    ):
        start = "[]"
        add = f"{accumulator}.extend({code(comprehension.elt.value)})"
    elif isinstance(comprehension, cst.ListComp):
        start, add = "[]", f"{accumulator}.append({code(comprehension.elt)})"
    elif isinstance(comprehension, cst.SetComp):
        start, add = "set()", f"{accumulator}.add({code(comprehension.elt)})"
    else:
        start = "{}"
        add = f"{accumulator}[{code(comprehension.key)}] = {code(comprehension.value)}"
    typed = f": {annotation}" if annotation else ""
    lines = [f"{accumulator}{typed} = {start}"]
    depth = 0
    clause: cst.CompFor | None = comprehension.for_in
    while clause is not None:
        lines.append(
            f"{INDENT * depth}for {code(clause.target)} in {one_line(clause.iter)}:",
        )
        depth += 1
        for condition in clause.ifs:
            lines.append(f"{INDENT * depth}if {one_line(condition.test)}:")
            depth += 1
        clause = clause.inner_for_in
    if copies_last_loop_variable(comprehension):
        lines.pop()
        iterable = one_line(last_clause(comprehension).iter)
        lines.append(f"{INDENT * (depth - 1)}{accumulator}.extend({iterable})")
    else:
        lines.append(f"{INDENT * depth}{add}")
    return list(cst.parse_module("\n".join(lines) + "\n").body)


class Hoister(cst.CSTTransformer):
    def __init__(self, used: Counter[str], taken: set[str], hint: str | None) -> None:
        self.statements: list[cst.BaseStatement] = []
        self._used = used
        self._taken = taken
        self._hint = hint
        self._blocked = 0
        self._blocking_calls: list[bool] = []
        self._keyword_hints: dict[int, str] = {}

    @override
    def visit_Lambda(self, node: cst.Lambda) -> bool:
        self._blocked += 1
        return True

    @override
    def leave_Lambda(
        self,
        original_node: cst.Lambda,
        updated_node: cst.Lambda,
    ) -> cst.BaseExpression:
        self._blocked -= 1
        return updated_node

    @override
    def visit_Call(self, node: cst.Call) -> bool:
        folding = is_folding_call(node)
        self._blocking_calls.append(folding)
        if folding:
            self._blocked += 1
        return True

    @override
    def leave_Call(
        self,
        original_node: cst.Call,
        updated_node: cst.Call,
    ) -> cst.BaseExpression:
        if self._blocking_calls.pop():
            self._blocked -= 1
        return updated_node

    @override
    def visit_IfExp_body(self, node: cst.IfExp) -> None:
        self._blocked += 1

    @override
    def leave_IfExp_body(self, node: cst.IfExp) -> None:
        self._blocked -= 1

    @override
    def visit_IfExp_orelse(self, node: cst.IfExp) -> None:
        self._blocked += 1

    @override
    def leave_IfExp_orelse(self, node: cst.IfExp) -> None:
        self._blocked -= 1

    @override
    def visit_BooleanOperation_right(self, node: cst.BooleanOperation) -> None:
        self._blocked += 1

    @override
    def leave_BooleanOperation_right(self, node: cst.BooleanOperation) -> None:
        self._blocked -= 1

    @override
    def visit_Arg(self, node: cst.Arg) -> bool:
        if node.keyword is not None and isinstance(node.value, COMPREHENSIONS):
            self._keyword_hints[id(node.value)] = node.keyword.value
        return True

    @override
    def visit_ListComp(self, node: cst.ListComp) -> bool:
        self._blocked += 1
        return True

    @override
    def visit_SetComp(self, node: cst.SetComp) -> bool:
        self._blocked += 1
        return True

    @override
    def visit_DictComp(self, node: cst.DictComp) -> bool:
        self._blocked += 1
        return True

    @override
    def visit_GeneratorExp(self, node: cst.GeneratorExp) -> bool:
        self._blocked += 1
        return True

    @override
    def leave_GeneratorExp(
        self,
        original_node: cst.GeneratorExp,
        updated_node: cst.GeneratorExp,
    ) -> cst.BaseExpression:
        self._blocked -= 1
        return updated_node

    @override
    def leave_ListComp(
        self,
        original_node: cst.ListComp,
        updated_node: cst.ListComp,
    ) -> cst.BaseExpression:
        return self._leave_comprehension(original_node, updated_node)

    @override
    def leave_SetComp(
        self,
        original_node: cst.SetComp,
        updated_node: cst.SetComp,
    ) -> cst.BaseExpression:
        return self._leave_comprehension(original_node, updated_node)

    @override
    def leave_DictComp(
        self,
        original_node: cst.DictComp,
        updated_node: cst.DictComp,
    ) -> cst.BaseExpression:
        return self._leave_comprehension(original_node, updated_node)

    def _leave_comprehension(
        self,
        original_node: cst.BaseComp,
        updated_node: cst.BaseComp,
    ) -> cst.BaseExpression:
        self._blocked -= 1
        if self._blocked > 0:
            return updated_node
        unsafe = Unsafe()
        updated_node.visit(unsafe)
        if unsafe.found:
            return updated_node
        base = self._keyword_hints.get(id(original_node)) or self._hint
        name = unique_name(
            base or accumulator_base(updated_node),
            self._taken,
            self._used,
        )
        self.statements.extend(loop_statements(updated_node, name, self._used, None))
        return cst.Name(name)


def target_hint(target: cst.BaseExpression) -> str | None:
    if isinstance(target, cst.Attribute):
        return target.attr.value
    return None


class Remaining(cst.CSTVisitor):
    def __init__(self) -> None:
        self.snippets: list[str] = []
        self._folding = 0

    @override
    def visit_Call(self, node: cst.Call) -> None:
        if is_folding_call(node):
            self._folding += 1

    @override
    def leave_Call(self, original_node: cst.Call) -> None:
        if is_folding_call(original_node):
            self._folding -= 1

    def _record(self, node: cst.BaseComp) -> None:
        if self._folding == 0:
            self.snippets.append(code(node)[:60])

    @override
    def visit_ListComp(self, node: cst.ListComp) -> None:
        self._record(node)

    @override
    def visit_SetComp(self, node: cst.SetComp) -> None:
        self._record(node)

    @override
    def visit_DictComp(self, node: cst.DictComp) -> None:
        self._record(node)


class Functions(cst.CSTTransformer):
    def __init__(self, module_names: Counter[str]) -> None:
        self._taken = set(module_names) | set(dir(builtins)) | set(keyword.kwlist)
        self._scopes: list[Counter[str]] = []
        self._returns: list[str | None] = []

    @override
    def visit_FunctionDef(self, node: cst.FunctionDef) -> bool:
        counter = NameCounter()
        node.visit(counter)
        self._scopes.append(counter.counts)
        self._returns.append(code(node.returns.annotation) if node.returns else None)
        return True

    @override
    def leave_FunctionDef(
        self,
        original_node: cst.FunctionDef,
        updated_node: cst.FunctionDef,
    ) -> cst.BaseStatement:
        self._scopes.pop()
        self._returns.pop()
        return updated_node

    @override
    def leave_IndentedBlock(
        self,
        original_node: cst.IndentedBlock,
        updated_node: cst.IndentedBlock,
    ) -> cst.BaseSuite:
        if not self._scopes:
            return updated_node
        body: list[cst.BaseStatement] = []
        for statement in updated_node.body:
            body.extend(self._expand(statement))
        return updated_node.with_changes(body=body)

    def _hoisted(
        self,
        expression: cst.BaseExpression,
    ) -> tuple[list[cst.BaseStatement], cst.BaseExpression]:
        hoister = Hoister(self._scopes[-1], self._taken, None)
        rewritten = cst.ensure_type(expression.visit(hoister), cst.BaseExpression)
        return hoister.statements, rewritten

    def _expand(self, statement: cst.BaseStatement) -> list[cst.BaseStatement]:
        if isinstance(statement, cst.If):
            hoisted, test = self._hoisted(statement.test)
            return [*hoisted, statement.with_changes(test=test)]
        if isinstance(statement, cst.For):
            hoisted, iterable = self._hoisted(statement.iter)
            return [*hoisted, statement.with_changes(iter=iterable)]
        if (
            not isinstance(statement, cst.SimpleStatementLine)
            or len(statement.body) != 1
        ):
            return [statement]
        return self._expand_line(statement)

    def _expand_line(
        self,
        statement: cst.SimpleStatementLine,
    ) -> list[cst.BaseStatement]:
        small = statement.body[0]
        direct = self._direct_assignment(statement, small)
        if direct is not None:
            return direct
        returned = self._direct_return(statement, small)
        if returned is not None:
            return returned
        hint = None
        if isinstance(small, cst.Assign) and len(small.targets) == 1:
            hint = target_hint(small.targets[0].target)
        hoister = Hoister(self._scopes[-1], self._taken, hint)
        rewritten = cst.ensure_type(small.visit(hoister), cst.BaseSmallStatement)
        if not hoister.statements:
            return [statement]
        first, *rest = hoister.statements
        carried = statement.with_changes(body=[rewritten], leading_lines=[])
        return [
            first.with_changes(leading_lines=statement.leading_lines),
            *rest,
            carried,
        ]

    def _direct_return(
        self,
        statement: cst.SimpleStatementLine,
        small: cst.BaseSmallStatement,
    ) -> list[cst.BaseStatement] | None:
        returns = self._returns[-1]
        annotation = returns.removesuffix(" | None") if returns else None
        if not isinstance(small, cst.Return) or not isinstance(
            small.value,
            COMPREHENSIONS,
        ):
            return None
        if annotation is None or not annotation.startswith(
            RETURN_PREFIXES[type(small.value)],
        ):
            return None
        unsafe = Unsafe()
        small.value.visit(unsafe)
        if unsafe.found:
            return None
        used = self._scopes[-1]
        name = unique_name(accumulator_base(small.value), self._taken, used)
        first, *rest = loop_statements(small.value, name, used, annotation)
        returned = statement.with_changes(
            body=[small.with_changes(value=cst.Name(name))],
            leading_lines=[],
        )
        return [
            first.with_changes(leading_lines=statement.leading_lines),
            *rest,
            returned,
        ]

    def _direct_assignment(
        self,
        statement: cst.SimpleStatementLine,
        small: cst.BaseSmallStatement,
    ) -> list[cst.BaseStatement] | None:
        annotation: str | None = None
        if isinstance(small, cst.Assign) and len(small.targets) == 1:
            target, value = small.targets[0].target, small.value
        elif isinstance(small, cst.AnnAssign) and small.value is not None:
            target, value = small.target, small.value
            annotation = code(small.annotation.annotation)
        else:
            return None
        if not isinstance(target, cst.Name) or not isinstance(value, COMPREHENSIONS):
            return None
        unsafe = Unsafe()
        value.visit(unsafe)
        counter = NameCounter()
        value.visit(counter)
        if unsafe.found or counter.counts[target.value] > 0:
            return None
        first, *rest = loop_statements(
            value,
            target.value,
            self._scopes[-1],
            annotation,
        )
        return [first.with_changes(leading_lines=statement.leading_lines), *rest]


class ComprehensionCodemod(Codemod):
    def __init__(self) -> None:
        self.path = ""
        self._left: list[str] = []

    @override
    def prepare(self, roots: list[Path], excluded: tuple[str, ...]) -> None:
        return None

    @override
    def transform(self, module: cst.Module) -> cst.Module:
        current = module
        for _ in range(MAXIMUM_PASSES):
            names = NameCounter()
            current.visit(names)
            rewritten = current.visit(Functions(names.counts))
            if rewritten.code == current.code:
                break
            current = rewritten
        remaining = Remaining()
        current.visit(remaining)
        for snippet in remaining.snippets:
            self._left.append(f"{self.path}: {snippet}")
        return current

    @override
    def skipped(self) -> list[str]:
        return self._left


if __name__ == "__main__":
    main(ComprehensionCodemod(), sys.argv[1:])
