# Copyright (C) 2026 jpkrajewski

from enum import StrEnum
from functools import lru_cache

from pydantic import BaseModel, ConfigDict


class ChaosFailure(StrEnum):
    MODERATION = "moderation"
    TIMEOUT = "timeout"
    DOWNLOAD = "download"


class FakeConstants(BaseModel):
    model_config = ConfigDict(frozen=True)

    scheme: str = "fake://"


@lru_cache(maxsize=1)
def fake_constants() -> FakeConstants:
    return FakeConstants()
