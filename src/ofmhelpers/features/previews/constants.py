# Copyright (C) 2026 jpkrajewski

from functools import lru_cache

from pydantic import BaseModel, ConfigDict


class PreviewsConstants(BaseModel):
    model_config = ConfigDict(frozen=True)

    guard_key: str = "previews:backfill"
    fails_to_block: int = 2
    retry_failed_s: int = 7 * 24 * 60 * 60


@lru_cache(maxsize=1)
def previews_constants() -> PreviewsConstants:
    return PreviewsConstants()
