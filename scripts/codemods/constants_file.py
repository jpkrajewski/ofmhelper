# Copyright (C) 2026 jpkrajewski

from pathlib import Path
from typing import override

import libcst as cst
from pydantic import BaseModel, ConfigDict

HEADER = "# Copyright (C) 2026 jpkrajewski\n"
MODEL_ATTRIBUTES = frozenset(dir(BaseModel))


def camel(name: str) -> str:
    return "".join(part.capitalize() for part in name.split("_"))


class Field(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    annotation: str
    value: str


class Target(BaseModel):
    model_config = ConfigDict(frozen=True)

    path: Path
    dotted: str
    class_name: str
    accessor: str
    exists: bool
    taken: frozenset[str]


def accessor_of(module: cst.Module) -> tuple[str, str] | None:
    classes = {
        statement.name.value
        for statement in module.body
        if isinstance(statement, cst.ClassDef)
        and "model_config" in cst.Module([]).code_for_node(statement)
    }
    for statement in module.body:
        if not isinstance(statement, cst.FunctionDef) or statement.params.params:
            continue
        returns = statement.returns
        decorated = any(
            "cache" in cst.Module([]).code_for_node(item)
            for item in statement.decorators
        )
        if (
            decorated
            and returns is not None
            and isinstance(returns.annotation, cst.Name)
            and returns.annotation.value in classes
        ):
            return returns.annotation.value, statement.name.value
    return None


def class_fields(module: cst.Module, class_name: str) -> frozenset[str]:
    names: set[str] = set()
    for statement in module.body:
        if isinstance(statement, cst.ClassDef) and statement.name.value == class_name:
            for line in statement.body.body:
                if isinstance(line, cst.SimpleStatementLine) and isinstance(
                    line.body[0],
                    cst.AnnAssign,
                ):
                    target = line.body[0].target
                    if isinstance(target, cst.Name):
                        names.add(target.value)
    return frozenset(names)


def target_for(folder: Path, dotted_package: str) -> Target:
    path = folder / "constants.py"
    class_name = f"{camel(folder.name)}Constants"
    accessor = f"{folder.name}_constants"
    dotted = f"{dotted_package}.constants"
    if not path.exists():
        return Target(
            path=path,
            dotted=dotted,
            class_name=class_name,
            accessor=accessor,
            exists=False,
            taken=frozenset(),
        )
    module = cst.parse_module(path.read_bytes().decode("utf-8"))
    found = accessor_of(module)
    if found is not None:
        class_name, accessor = found
    return Target(
        path=path,
        dotted=dotted,
        class_name=class_name,
        accessor=accessor,
        exists=True,
        taken=class_fields(module, class_name),
    )


def class_source(target: Target, fields: list[Field]) -> str:
    lines = [
        f"class {target.class_name}(BaseModel):",
        "    model_config = ConfigDict(frozen=True)",
        "",
    ]
    for field in fields:
        lines.append(f"    {field.name}: {field.annotation} = {field.value}")
    lines += [
        "",
        "",
        "@lru_cache(maxsize=1)",
        f"def {target.accessor}() -> {target.class_name}:",
        f"    return {target.class_name}()",
    ]
    return "\n".join(lines) + "\n"


def new_file(target: Target, fields: list[Field]) -> str:
    imports = ["from functools import lru_cache"]
    if any("re." in field.annotation for field in fields):
        imports.insert(0, "import re")
    imports.append("")
    imports.append("from pydantic import BaseModel, ConfigDict")
    return f"{HEADER}\n" + "\n".join(imports) + "\n\n\n" + class_source(target, fields)


class Appender(cst.CSTTransformer):
    def __init__(
        self,
        target: Target,
        fields: list[Field],
        *,
        needs_class: bool,
    ) -> None:
        self._target = target
        self._fields = fields
        self._needs_class = needs_class

    @override
    def leave_ClassDef(
        self,
        original_node: cst.ClassDef,
        updated_node: cst.ClassDef,
    ) -> cst.BaseStatement:
        if self._needs_class or updated_node.name.value != self._target.class_name:
            return updated_node
        added = [
            cst.parse_statement(f"{field.name}: {field.annotation} = {field.value}\n")
            for field in self._fields
        ]
        body = updated_node.body
        return updated_node.with_changes(
            body=body.with_changes(body=[*body.body, *added]),
        )


def with_imports(module: cst.Module, wanted: list[str]) -> cst.Module:
    code = module.code
    missing = [line for line in wanted if line not in code]
    if not missing:
        return module
    additions = [cst.parse_statement(f"{line}\n") for line in missing]
    return module.with_changes(body=[*additions, *module.body])


def updated_source(target: Target, fields: list[Field]) -> str:
    if not target.exists:
        return new_file(target, fields)
    module = cst.parse_module(target.path.read_bytes().decode("utf-8"))
    has_class = target.class_name in {
        statement.name.value
        for statement in module.body
        if isinstance(statement, cst.ClassDef)
    }
    has_accessor = accessor_of(module) is not None
    if has_class and has_accessor:
        module = module.visit(Appender(target, fields, needs_class=False))
    else:
        tail = cst.parse_module("\n" + class_source(target, fields)).body
        module = module.with_changes(body=[*module.body, *tail])
    wanted = [
        "from functools import lru_cache",
        "from pydantic import BaseModel, ConfigDict",
    ]
    if any("re." in field.annotation for field in fields):
        wanted.append("import re")
    return with_imports(module, wanted).code
