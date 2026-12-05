# Copyright (C) 2026 jpkrajewski

from typing import Any

from pydantic import BaseModel, ConfigDict, Field, JsonValue, TypeAdapter
lazy import httpx

json_value = TypeAdapter(JsonValue)


class TimeoutExtension(BaseModel):
    read: float | None = None


def read_timeout(request: httpx.Request) -> float | None:
    return TimeoutExtension.model_validate(request.extensions.get("timeout") or {}).read


class JsonSchemaSpec(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    schema_: dict[str, Any] | None = Field(default=None, alias="schema")


class ResponseFormat(BaseModel):
    json_schema: JsonSchemaSpec | None = None


class ContentPart(BaseModel):
    type: str | None = None


class ChatMessage(BaseModel):
    content: str | list[ContentPart] | None = None


class ChatRequest(BaseModel):
    model: str | None = None
    messages: list[ChatMessage] = Field(default_factory=list)
    response_format: ResponseFormat | None = None

    def image_count(self) -> int:
        total = 0
        for message in self.messages:
            if isinstance(message.content, list):
                total += sum(1 for part in message.content if part.type == "image_url")
        return total

    def schema_sent(self) -> dict[str, Any] | None:
        if self.response_format is None or self.response_format.json_schema is None:
            return None
        return self.response_format.json_schema.schema_


def field[T](item: dict[str, T], camel: str, snake: str) -> T | None:
    return item.get(camel, item.get(snake))


def example(schema: dict[str, Any], defs: dict[str, Any] | None = None) -> JsonValue:
    defs = schema.get("$defs", {}) if defs is None else defs
    if "$ref" in schema:
        return example(defs[str(schema["$ref"]).rsplit("/", 1)[-1]], defs)
    if "enum" in schema:
        return json_value.validate_python(schema["enum"][0])
    if "const" in schema:
        return json_value.validate_python(schema["const"])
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
