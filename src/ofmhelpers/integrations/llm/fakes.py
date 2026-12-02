# Copyright (C) 2026 jpkrajewski

from typing import Any, cast

lazy from pydantic import JsonValue


def field[T](item: dict[str, T], camel: str, snake: str) -> T | None:
    return item.get(camel, item.get(snake))


def example(schema: dict[str, Any], defs: dict[str, Any] | None = None) -> JsonValue:
    defs = schema.get("$defs", {}) if defs is None else defs
    if "$ref" in schema:
        return example(defs[str(schema["$ref"]).rsplit("/", 1)[-1]], defs)
    if "enum" in schema:
        return cast("JsonValue", schema["enum"][0])
    if "const" in schema:
        return cast("JsonValue", schema["const"])
    for key in ("anyOf", "oneOf", "allOf"):
        options = []
        for option in schema.get(key, []):
            if option.get("type") != "null":
                options.append(option)
        if options:
            return example(options[0], defs)
    kind = schema.get("type")
    if kind == "object":
        props = schema.get("properties", {})
        mapping = {}
        for name, sub in props.items():
            mapping[name] = example(sub, defs)
        return mapping
    plain: dict[str, Any] = {
        "array": [],
        "string": "",
        "boolean": True,
        "integer": 0,
        "number": 0,
    }
    return plain.get(str(kind))
