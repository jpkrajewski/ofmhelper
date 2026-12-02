# Copyright (C) 2026 jpkrajewski

from enum import StrEnum
from functools import lru_cache

from pydantic import BaseModel, ConfigDict


class LinkProviderKey(StrEnum):
    SELF = "self"


class ShortLinksConstants(BaseModel):
    model_config = ConfigDict(frozen=True)

    max_stat_days: int = 366
    axis_steps: tuple[float, ...] = (1, 2, 2.5, 5, 10)
    source_platform: str = "instagram"
    stat_periods: tuple[int, ...] = (1, 7, 30, 90)


@lru_cache(maxsize=1)
def short_links_constants() -> ShortLinksConstants:
    return ShortLinksConstants()
