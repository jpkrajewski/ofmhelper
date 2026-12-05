# Copyright (C) 2026 jpkrajewski

import sys
from pathlib import Path
from typing import override

import libcst as cst
from libcst.metadata import (
    BaseAssignment,
    GlobalScope,
    MetadataWrapper,
    ScopeProvider,
)

from codemods.constant_plan import (
    Candidates,
    Constant,
    ImportFroms,
    Mentions,
    code,
    dotted_of,
    field_name,
    import_source,
    module_aliases,
)
from codemods.constants_file import Field, Target, target_for, updated_source
from codemods.runner import Codemod, Run, main

EXTRA_ROOTS = (Path("scripts"), Path("alembic"), Path(".claude/hooks"))


class Plan:
    def __init__(self) -> None:
        self.constants: dict[tuple[str, str], Constant] = {}
        self.left: list[str] = []
        self.reserved: dict[Path, set[str]] = {}

    def drop(self, module: str, name: str, reason: str) -> None:
        if self.constants.pop((module, name), None) is not None:
            self.left.append(f"{module}.{name}: {reason}")

    def drop_dependents(self) -> None:
        changed = True
        while changed:
            changed = False
            for (module, name), constant in list(self.constants.items()):
                if any((module, used) not in self.constants for used in constant.uses):
                    self.drop(module, name, "its value uses a constant that stays")
                    changed = True


class Rewrite(cst.CSTTransformer):
    def __init__(
        self,
        replacements: dict[int, cst.BaseExpression],
        removed: set[int],
        aliases: dict[int, set[str]],
        imports: list[str],
    ) -> None:
        self._replacements = replacements
        self._removed = removed
        self._aliases = aliases
        self._imports = imports

    @override
    def leave_Name(
        self,
        original_node: cst.Name,
        updated_node: cst.Name,
    ) -> cst.BaseExpression:
        return self._replacements.get(id(original_node), updated_node)

    @override
    def leave_LazyImportFrom(
        self,
        original_node: cst.LazyImportFrom,
        updated_node: cst.LazyImportFrom,
    ) -> cst.BaseSmallStatement:
        return self.leave_ImportFrom(original_node, updated_node)

    @override
    def leave_ImportFrom(
        self,
        original_node: cst.ImportFrom | cst.LazyImportFrom,
        updated_node: cst.ImportFrom | cst.LazyImportFrom,
    ) -> cst.BaseSmallStatement:
        moved = self._aliases.get(id(original_node))
        if not moved or isinstance(updated_node.names, cst.ImportStar):
            return updated_node
        kept = [alias for alias in updated_node.names if code(alias.name) not in moved]
        if not kept:
            return updated_node
        kept[-1] = kept[-1].with_changes(comma=cst.MaybeSentinel.DEFAULT)
        return updated_node.with_changes(names=kept)

    @override
    def leave_SimpleStatementLine(
        self,
        original_node: cst.SimpleStatementLine,
        updated_node: cst.SimpleStatementLine,
    ) -> cst.BaseStatement | cst.RemovalSentinel:
        if len(original_node.body) == 1 and id(original_node.body[0]) in self._removed:
            return cst.RemoveFromParent()
        return updated_node

    @override
    def leave_Module(
        self,
        original_node: cst.Module,
        updated_node: cst.Module,
    ) -> cst.Module:
        if not self._imports:
            return updated_node
        body = list(updated_node.body)
        last = 0
        for index, statement in enumerate(body):
            if isinstance(statement, cst.SimpleStatementLine) and isinstance(
                statement.body[0],
                cst.Import | cst.ImportFrom | cst.LazyImport | cst.LazyImportFrom,
            ):
                last = index + 1
        added = [cst.parse_statement(f"{line}\n") for line in self._imports]
        return updated_node.with_changes(body=[*body[:last], *added, *body[last:]])


def emptied_imports(
    statements: list[cst.ImportFrom | cst.LazyImportFrom],
    aliases: dict[int, set[str]],
) -> set[int]:
    emptied: set[int] = set()
    for statement in statements:
        moved_names = aliases.get(id(statement))
        if not moved_names or isinstance(statement.names, cst.ImportStar):
            continue
        if {code(alias.name) for alias in statement.names} == moved_names:
            emptied.add(id(statement))
    return emptied


class UppercaseConstantCodemod(Codemod):
    def __init__(self) -> None:
        self._plan = Plan()
        self._targets: dict[Path, Target] = {}
        self._excluded: tuple[str, ...] = ()

    @override
    def prepare(self, roots: list[Path], excluded: tuple[str, ...]) -> None:
        self._excluded = excluded
        modules: dict[Path, cst.Module] = {}
        for path in Run(roots, ()).files():
            try:
                modules[path] = cst.parse_module(path.read_bytes().decode("utf-8"))
            except cst.ParserSyntaxError:
                continue
        for path, module in modules.items():
            if self._defines(path):
                self._candidates(path, module)
        self._block_by_mentions(modules)
        self._block_by_imports(modules)
        self._plan.drop_dependents()

    def _defines(self, path: Path) -> bool:
        return (
            "src" in path.parts
            and path.name != "constants.py"
            and not any(part in self._excluded for part in path.parts)
        )

    def _candidates(self, path: Path, module: cst.Module) -> None:
        candidates = Candidates(module, path)
        candidates.collect()
        self._plan.left.extend(candidates.refused)
        dotted = dotted_of(path)
        target = self._target(path)
        reserved = self._plan.reserved.setdefault(target.path, set(target.taken))
        for name, annotation, value, uses in candidates.found:
            field = field_name(name)
            if field in reserved:
                field = f"{path.stem}_{field}"
            if field in reserved:
                self._plan.left.append(
                    f"{dotted}.{name}: field name taken in {target.path}",
                )
                continue
            reserved.add(field)
            self._plan.constants[(dotted, name)] = Constant(
                name=name,
                field=Field(name=field, annotation=annotation, value=value),
                module=dotted,
                target=target,
                uses=uses,
            )

    def _target(self, path: Path) -> Target:
        folder = path.parent
        if folder not in self._targets:
            package = dotted_of(path.with_name("__init__.py"))
            self._targets[folder] = target_for(folder, package)
        return self._targets[folder]

    def _block_by_mentions(self, modules: dict[Path, cst.Module]) -> None:
        for path, module in modules.items():
            mentions = Mentions()
            module.visit(mentions)
            aliases = module_aliases(
                module,
                dotted_of(path),
                is_package=path.name == "__init__.py",
            )
            for key in list(self._plan.constants):
                stem = key[0].rsplit(".", 1)[-1]
                if any(
                    receiver == key[0]
                    or aliases.get(receiver) == key[0]
                    or receiver.rsplit(".", 1)[-1] in {stem, f"_{stem}"}
                    for receiver, attribute in mentions.receivers
                    if attribute == key[1]
                ):
                    self._plan.drop(*key, "used as an attribute of its module")
                elif key[1] in mentions.strings:
                    self._plan.drop(*key, "named in a string (monkeypatch or lookup)")

    def _block_by_imports(self, modules: dict[Path, cst.Module]) -> None:
        for path, module in modules.items():
            outside = any(part in self._excluded for part in path.parts)
            self._block_module(module, path, outside=outside)
        for extra in EXTRA_ROOTS:
            for path in sorted(extra.rglob("*.py")) if extra.exists() else []:
                try:
                    module = cst.parse_module(path.read_bytes().decode("utf-8"))
                except cst.ParserSyntaxError:
                    continue
                self._block_module(module, path, outside=True)

    def _block_module(self, module: cst.Module, path: Path, *, outside: bool) -> None:
        finder = ImportFroms()
        module.visit(finder)
        mentions = Mentions()
        module.visit(mentions)
        for statement in finder.found:
            if isinstance(statement.names, cst.ImportStar):
                continue
            source = import_source(
                statement,
                dotted_of(path),
                is_package=path.name == "__init__.py",
            )
            for alias in statement.names:
                key = (source, code(alias.name))
                bound = code(alias.asname.name if alias.asname else alias.name)
                if key not in self._plan.constants:
                    continue
                if outside:
                    self._plan.drop(
                        *key,
                        "imported from a folder this run leaves alone",
                    )
                elif path.name == "__init__.py" or bound in mentions.strings:
                    self._plan.drop(*key, "re-exported by a package or in __all__")

    @override
    def transform(self, module: cst.Module) -> cst.Module:
        path = Path(self.path)
        if path.name == "constants.py":
            return module
        current = dotted_of(path)
        scopes = MetadataWrapper(module, unsafe_skip_copy=True).resolve(ScopeProvider)
        finder = ImportFroms()
        module.visit(finder)
        definitions = self._definitions(module)
        replacements: dict[int, cst.BaseExpression] = {}
        removed: set[int] = set()
        aliases: dict[int, set[str]] = {}
        imports: list[str] = []
        for scope in dict.fromkeys(scopes.values()):
            if scope is None:
                continue
            for assignment in scope.assignments:
                constant = self._plan.constants.get((current, assignment.name))
                node = assignment.node
                if (
                    isinstance(scope, GlobalScope)
                    and constant is not None
                    and id(node) in definitions
                ):
                    removed.add(id(definitions[id(node)]))
                    self._reference(assignment, constant, replacements, imports)
                elif isinstance(node, cst.ImportFrom | cst.LazyImportFrom):
                    source = import_source(
                        node,
                        current,
                        is_package=path.name == "__init__.py",
                    )
                    for alias in self._aliases(node):
                        moved = self._plan.constants.get((source, code(alias.name)))
                        bound = alias.asname.name if alias.asname else alias.name
                        if moved is not None and code(bound) == assignment.name:
                            aliases.setdefault(id(node), set()).add(code(alias.name))
                            self._reference(assignment, moved, replacements, imports)
        removed |= emptied_imports(finder.found, aliases)
        if not replacements and not removed and not aliases:
            return module
        return module.visit(
            Rewrite(replacements, removed, aliases, list(dict.fromkeys(imports))),
        )

    def _aliases(
        self,
        statement: cst.ImportFrom | cst.LazyImportFrom,
    ) -> list[cst.ImportAlias]:
        if isinstance(statement.names, cst.ImportStar):
            return []
        return list(statement.names)

    def _definitions(self, module: cst.Module) -> dict[int, cst.BaseSmallStatement]:
        found: dict[int, cst.BaseSmallStatement] = {}
        for statement in module.body:
            if (
                not isinstance(statement, cst.SimpleStatementLine)
                or len(statement.body) != 1
            ):
                continue
            small = statement.body[0]
            if isinstance(small, cst.Assign) and len(small.targets) == 1:
                found[id(small.targets[0].target)] = small
            elif isinstance(small, cst.AnnAssign):
                found[id(small.target)] = small
        return found

    def _reference(
        self,
        assignment: BaseAssignment,
        constant: Constant,
        replacements: dict[int, cst.BaseExpression],
        imports: list[str],
    ) -> None:
        target = constant.target
        for access in assignment.references:
            replacements[id(access.node)] = cst.Attribute(
                value=cst.Call(func=cst.Name(target.accessor)),
                attr=cst.Name(constant.field.name),
            )
        imports.append(f"from {target.dotted} import {target.accessor}")

    @override
    def finish(self) -> None:
        grouped: dict[Path, list[Field]] = {}
        for constant in self._plan.constants.values():
            grouped.setdefault(constant.target.path, []).append(constant.field)
        for path, fields in grouped.items():
            target = next(item for item in self._targets.values() if item.path == path)
            path.write_bytes(updated_source(target, fields).encode("utf-8"))

    @override
    def skipped(self) -> list[str]:
        return self._plan.left


if __name__ == "__main__":
    main(UppercaseConstantCodemod(), sys.argv[1:])
