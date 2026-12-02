# Copyright (C) 2026 jpkrajewski

import re
from functools import lru_cache

from pydantic import BaseModel, ConfigDict


class GeminiConstants(BaseModel):
    model_config = ConfigDict(frozen=True)

    fake_key: str = "fake-gemini-key"
    fake_key_2: str = "fake-gemini-key-2"
    host: str = "generativelanguage.googleapis.com"
    models: frozenset[str] = frozenset(
        {
            "gemini-3.8-flash",
            "gemini-3.6-flash",
            "gemini-3.5-flash",
            "gemini-3.5-flash-lite",
            "gemini-3.1-flash-lite",
        },
    )
    usage: dict[str, int] = {
        "promptTokenCount": 1200,
        "thoughtsTokenCount": 300,
        "candidatesTokenCount": 80,
        "totalTokenCount": 1580,
    }
    refused: set[str] = {
        "SAFETY",
        "PROHIBITED_CONTENT",
        "BLOCKLIST",
        "SPII",
        "RECITATION",
        "IMAGE_SAFETY",
        "IMAGE_PROHIBITED_CONTENT",
    }
    file_poll_s: float = 2.0
    cancelled: int = 499
    duration: re.Pattern[str] = re.compile(r"^(\d+(?:\.\d+)?)s$")


@lru_cache(maxsize=1)
def gemini_constants() -> GeminiConstants:
    return GeminiConstants()
