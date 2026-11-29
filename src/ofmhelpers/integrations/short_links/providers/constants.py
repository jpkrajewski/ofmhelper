# Copyright (C) 2026 jpkrajewski

import re
from enum import StrEnum
from functools import lru_cache

from pydantic import BaseModel, ConfigDict


class BouncyField(StrEnum):
    DESTINATION = "destination"
    FORCE_ADULT_WARNING = "forceAdultWarning"
    ADULT_CONTENT_CHECKPOINT = "adultContentCheckpoint"


class OopsiePageType(StrEnum):
    DIRECT = "direct"


class ShortLinksConstants(BaseModel):
    model_config = ConfigDict(frozen=True)

    turn_script: str = """
local now = tonumber(ARGV[1])
local gap = tonumber(ARGV[2])
local nxt = tonumber(redis.call('GET', KEYS[1]) or '0')
local at = math.max(now, nxt)
redis.call('SET', KEYS[1], tostring(at + gap), 'PX', math.ceil(gap * 1000) + 60000)
return tostring(at - now)
"""
    bouncy_page_size: int = 100
    bouncy_quota_codes: frozenset[str] = frozenset(
        {"TOTAL_LINK_LIMIT_REACHED", "plan_upgrade_required"},
    )
    oopsie_hour_label: re.Pattern[str] = re.compile(r"\d{2}:00")


@lru_cache(maxsize=1)
def short_links_constants() -> ShortLinksConstants:
    return ShortLinksConstants()
