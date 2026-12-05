# Copyright (C) 2026 jpkrajewski

from functools import lru_cache

from pydantic import BaseModel, ConfigDict


class SendersConstants(BaseModel):
    model_config = ConfigDict(frozen=True)

    max_title: int = 256
    cut: str = "…"
    max_text: int = 3000


@lru_cache(maxsize=1)
def senders_constants() -> SendersConstants:
    return SendersConstants()
