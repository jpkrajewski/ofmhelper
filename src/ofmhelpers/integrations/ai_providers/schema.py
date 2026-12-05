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

    def default_extension(self) -> str:
        match self:
            case OutputKind.IMAGE:
                return "png"
            case OutputKind.VIDEO:
                return "mp4"


class ScalarType(StrEnum):
    STRING = "string"
    INTEGER = "integer"
    NUMBER = "number"
    BOOLEAN = "boolean"

    def python_type(self) -> type:
        match self:
            case ScalarType.STRING:
                return str
            case ScalarType.INTEGER:
                return int
            case ScalarType.NUMBER:
                return float
            case ScalarType.BOOLEAN:
                return bool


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
