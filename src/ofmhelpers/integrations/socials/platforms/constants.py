# Copyright (C) 2026 jpkrajewski

from functools import lru_cache

from pydantic import BaseModel, ConfigDict


class PlatformsConstants(BaseModel):
    model_config = ConfigDict(frozen=True)

    day_s: int = 86400
    lock: str = "lock:accounts-apify"
    small_avatar: str = "_normal."
    big_avatar: str = "_400x400."


@lru_cache(maxsize=1)
def platforms_constants() -> PlatformsConstants:
    return PlatformsConstants()
