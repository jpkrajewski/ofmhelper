# Copyright (C) 2026 jpkrajewski

import argparse
import subprocess
import sys
import tempfile
import typing
from pathlib import Path
from types import MappingProxyType, NoneType, UnionType

from pydantic import BaseModel, ConfigDict, Field, JsonValue
from sqlalchemy import (
    ARRAY,
    BigInteger,
    Boolean,
    Column,
    Date,
    DateTime,
    Enum,
    Float,
    Integer,
    Numeric,
    String,
    Text,
)
lazy from sqlalchemy.orm import ColumnProperty, DeclarativeBase
lazy from sqlalchemy.types import TypeEngine

from ofmhelpers.db.encrypted import EncryptedText
from ofmhelpers.db.json_column import PydanticJSONB
from ofmhelpers.db.models import Base

GENERATOR = "datamodel-code-generator==0.106.0"
RUFF = "ruff==0.17.2"
OUTPUT = Path("src/ofmhelpers/db/records.py")
HEADER = "# Copyright (C) 2026 jpkrajewski"
TEMPLATE_DATA = '{"#all#": {"config": {"from_attributes": true}}}'
NULL: dict[str, JsonValue] = {"type": "null"}
COLUMN_TYPES: MappingProxyType[type[TypeEngine[typing.Any]], dict[str, JsonValue]] = (
    MappingProxyType(
        {
            Integer: {"type": "integer"},
            BigInteger: {"type": "integer"},
            String: {"type": "string"},
            Text: {"type": "string"},
            Boolean: {"type": "boolean"},
            Float: {"type": "number"},
            Numeric: {"type": "string", "format": "decimal"},
            Date: {"type": "string", "format": "date"},
            EncryptedText: {"type": "string", "customTypePath": "pydantic.SecretStr"},
        },
    )
)
PYTHON_TYPES: MappingProxyType[type, dict[str, JsonValue]] = MappingProxyType(
    {
        str: {"type": "string"},
        int: {"type": "integer"},
        float: {"type": "number"},
        bool: {"type": "boolean"},
        NoneType: NULL,
    },
)


class UnknownColumnTypeError(Exception):
    pass


class RecordSchema(BaseModel):
    model_config = ConfigDict(frozen=True)

    type: str = "object"
    title: str
    properties: dict[str, dict[str, JsonValue]]
    required: list[str]


class RecordsSchema(BaseModel):
    model_config = ConfigDict(frozen=True)

    dialect: str = Field(
        default="https://json-schema.org/draft/2020-12/schema",
        serialization_alias="$schema",
    )
    definitions: dict[str, RecordSchema] = Field(serialization_alias="$defs")


def record_name(row_class: type[DeclarativeBase]) -> str:
    return row_class.__name__.removesuffix("Row") + "Record"


def import_path(named: type | typing.TypeAliasType) -> str:
    return f"{named.__module__}.{named.__name__}"


def python_type_schema(
    declared: typing.TypeForm[typing.Any],
    spot: str,
) -> dict[str, JsonValue]:
    arguments = typing.get_args(declared)
    origin = typing.get_origin(declared)
    if origin is typing.Union or origin is UnionType:
        options: list[JsonValue] = []
        for option in arguments:
            options.append(python_type_schema(option, spot))
        return {"anyOf": options}
    if origin is dict:
        return {
            "type": "object",
            "additionalProperties": python_type_schema(arguments[1], spot),
        }
    if origin is list:
        return {"type": "array", "items": python_type_schema(arguments[0], spot)}
    if isinstance(declared, typing.TypeAliasType):
        return {"customTypePath": import_path(declared)}
    if isinstance(declared, type):
        if issubclass(declared, BaseModel):
            return {"type": "object", "customTypePath": import_path(declared)}
        known = PYTHON_TYPES.get(declared)
        if known is not None:
            return known
    msg = f"{spot}: the JSON column type {declared!r} has no record type"
    raise UnknownColumnTypeError(msg)


def column_type_schema(
    column_type: TypeEngine[typing.Any],
    spot: str,
) -> dict[str, JsonValue]:
    match column_type:
        case DateTime(timezone=True):
            return {"type": "string", "format": "date-time"}
        case Enum(enum_class=enum_class) if enum_class is not None:
            return {"type": "string", "customTypePath": import_path(enum_class)}
        case ARRAY(item_type=item_type):
            return {"type": "array", "items": column_type_schema(item_type, spot)}
        case _:
            known = COLUMN_TYPES.get(type(column_type))
    if known is None:
        msg = f"{spot}: the column type {column_type!r} has no record type"
        raise UnknownColumnTypeError(msg)
    return known


def field_schema(
    row_class: type[DeclarativeBase],
    prop: ColumnProperty[typing.Any],
) -> dict[str, JsonValue]:
    column = prop.columns[0]
    spot = f"{row_class.__tablename__}.{prop.key}"
    if isinstance(column.type, PydanticJSONB):
        schema = python_type_schema(column.type.value_type, spot)
    else:
        schema = column_type_schema(column.type, spot)
    if isinstance(column, Column) and column.nullable:
        return {"anyOf": [schema, NULL]}
    return schema


def record_schema(row_class: type[DeclarativeBase]) -> RecordSchema:
    properties: dict[str, dict[str, JsonValue]] = {}
    required: list[str] = []
    for prop in row_class.__mapper__.column_attrs:
        if prop.deferred:
            continue
        properties[prop.key] = field_schema(row_class, prop)
        required.append(prop.key)
    return RecordSchema(
        title=record_name(row_class),
        properties=properties,
        required=required,
    )


def records_schema(base: type[DeclarativeBase]) -> RecordsSchema:
    row_classes: list[type[DeclarativeBase]] = []
    for mapper in base.registry.mappers:
        row_classes.append(mapper.class_)
    definitions: dict[str, RecordSchema] = {}
    for row_class in sorted(row_classes, key=record_name):
        definitions[record_name(row_class)] = record_schema(row_class)
    return RecordsSchema(definitions=definitions)


def codegen_command(schema_path: Path, output: Path, *, check: bool) -> list[str]:
    command = [
        "uvx",
        "--from",
        GENERATOR,
        "--with",
        RUFF,
        "datamodel-codegen",
        "--input",
        str(schema_path),
        "--input-file-type",
        "jsonschema",
        "--output",
        str(output),
        "--output-model-type",
        "pydantic_v2.BaseModel",
        "--target-python-version",
        "3.15",
        "--output-datetime-class",
        "datetime",
        "--use-standard-collections",
        "--use-union-operator",
        "--use-exact-imports",
        "--enum-field-as-literal",
        "none",
        "--enable-faux-immutability",
        "--extra-template-data",
        TEMPLATE_DATA,
        "--skip-root-model",
        "--keep-model-order",
        "--disable-timestamp",
        "--custom-file-header",
        HEADER,
        "--formatters",
        "ruff-check",
        "ruff-format",
    ]
    if check:
        command.append("--check")
    return command


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        description="Write db/records.py: one frozen record per mapped table.",
    )
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--output", type=Path, default=OUTPUT)
    arguments = parser.parse_args(argv)
    try:
        schema = records_schema(Base)
    except UnknownColumnTypeError as error:
        sys.stderr.write(f"{error}\n")
        return 1
    with tempfile.TemporaryDirectory() as folder:
        schema_path = Path(folder) / "records.schema.json"
        schema_path.write_text(
            schema.model_dump_json(by_alias=True, indent=2),
            encoding="utf-8",
        )
        command = codegen_command(schema_path, arguments.output, check=arguments.check)
        return subprocess.run(command, check=False).returncode


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
