# Copyright (C) 2026 jpkrajewski

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, HttpUrl

type PinDescription = Annotated[str, Field(max_length=500)]


class ModelPreset(BaseModel):
    model_config = ConfigDict(frozen=True)

    key: str = Field(pattern=r"^[a-z0-9][a-z0-9_-]{0,39}$")
    creator: str
    title: str = Field(max_length=100)
    board: str = Field(max_length=50)
    target: str
    destination: HttpUrl
    domain: str
    slug: str
    instagram: list[str] = Field(default_factory=list)
    descriptions: list[PinDescription] = Field(min_length=1)
