# Copyright (C) 2026 jpkrajewski

import mimetypes
from enum import StrEnum
from pathlib import Path
from typing import Annotated, Literal, Self
lazy from collections.abc import Iterable, Sequence

from pydantic import BaseModel, ConfigDict, Field

from ofmhelpers.integrations.llm.errors import LLMInputError


class LLMUse(StrEnum):
    VIDEO = "video"
    CHAT = "chat"


class LLMType(StrEnum):
    CEREBRAS = "cerebras"
    GEMINI = "gemini"
    GROQ = "groq"


class MediaKind(StrEnum):
    IMAGE = "image"
    VIDEO = "video"
    AUDIO = "audio"


class TextPart(BaseModel):
    type: Literal["text"] = "text"
    text: str = Field(min_length=1)


class MediaPart(BaseModel):
    type: Literal["media"] = "media"
    path: Path
    mime_type: str
    kind: MediaKind

    @classmethod
    def of(cls, path: Path) -> Self:
        mime = mimetypes.guess_type(path.name)[0] or ""
        family = mime.split("/", 1)[0]
        if family not in MediaKind.__members__.values():
            msg = f"{path.name} is not an image, video or audio file"
            raise LLMInputError(msg)
        return cls(path=path, mime_type=mime, kind=MediaKind(family))


Part = Annotated[TextPart | MediaPart, Field(discriminator="type")]


class Prompt(BaseModel):
    parts: list[Part] = Field(min_length=1)
    system: str = ""
    temperature: float | None = Field(default=None, ge=0, le=2)

    @classmethod
    def of(
        cls,
        items: Sequence[str | Path],
        system: str = "",
        temperature: float | None = None,
    ) -> Self:
        parts: list[TextPart | MediaPart] = []
        for item in items:
            parts.append(
                TextPart(text=item) if isinstance(item, str) else MediaPart.of(item),
            )
        return cls(parts=parts, system=system, temperature=temperature)

    @property
    def media(self) -> list[MediaPart]:
        items_2: list[MediaPart] = []
        for part in self.parts:
            if isinstance(part, MediaPart):
                items_2.append(part)
        return items_2


class Usage(BaseModel):
    model_config = ConfigDict(frozen=True)

    input_tokens: int | None = None
    thinking_tokens: int | None = None
    output_tokens: int | None = None

    @classmethod
    def summed(cls, usages: Iterable[Self]) -> Self:
        found = list(usages)
        return cls(
            input_tokens=_total(u.input_tokens for u in found),
            thinking_tokens=_total(u.thinking_tokens for u in found),
            output_tokens=_total(u.output_tokens for u in found),
        )


def _total(counts: Iterable[int | None]) -> int | None:
    known = []
    for count in counts:
        if count is not None:
            known.append(count)
    return sum(known) if known else None


class Reply(BaseModel):
    model_config = ConfigDict(frozen=True)

    text: str
    usage: Usage = Usage()
