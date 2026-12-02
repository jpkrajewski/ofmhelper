# Copyright (C) 2026 jpkrajewski

import re
from enum import StrEnum
from functools import lru_cache

from pydantic import BaseModel, ConfigDict


class ProviderType(StrEnum):
    KIE = "kie"
    HIGGSFIELD = "higgsfield"
    RUNNINGHUB = "runninghub"
    ELYUM = "elyum"
    APIYI = "apiyi"
    FAKE = "fake"
    FAKE_RED_FIRST = "fake_red_first"
    FAKE_CHAOS = "fake_chaos"


class AiProvidersConstants(BaseModel):
    model_config = ConfigDict(frozen=True)

    prefix: str = "aigen:hosted:"
    token_bytes: int = 32
    token_max: int = 64
    http_error: int = 400
    jitter: float = 0.25
    callback_path: str = "/events/ai"
    job_key: re.Pattern[str] = re.compile(
        r"^(?P<job>[A-Za-z0-9-]{1,64})(?::(?P<part>\d{1,4}))?$",
    )
    tasks_prefix: str = "aigen:task:"
    sent_prefix: str = "aigen:sent:"
    uploads_http_error: int = 400


@lru_cache(maxsize=1)
def ai_providers_constants() -> AiProvidersConstants:
    return AiProvidersConstants()
