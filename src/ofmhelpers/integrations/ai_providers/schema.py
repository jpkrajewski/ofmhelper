# Copyright (C) 2026 jpkrajewski

from enum import StrEnum

from pydantic import BaseModel


class MediaKind(StrEnum):
    IMAGE = "image"
    VIDEO = "video"
    AUDIO = "audio"


class OutputKind(StrEnum):
    IMAGE = "image"
    VIDEO = "video"


class ScalarType(StrEnum):
    STRING = "string"
    INTEGER = "integer"
    NUMBER = "number"
    BOOLEAN = "boolean"


class PromptUse(StrEnum):
    REQUIRED = "required"
    OPTIONAL = "optional"
    NONE = "none"


class ProviderChoice(BaseModel):
    name: str
    label: str
    needs_key: bool
    notice: str = ""


class KeySlot(BaseModel):
    id: str
    label: str


class ModelChoice(BaseModel):
    key: str
    provider: str
    label: str
    family: str
    kind: OutputKind
    prompt: PromptUse
    default_prompt: str | None = None
