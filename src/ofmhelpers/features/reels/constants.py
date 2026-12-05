# Copyright (C) 2026 jpkrajewski

from functools import lru_cache

from pydantic import BaseModel, ConfigDict


class ReelsConstants(BaseModel):
    model_config = ConfigDict(frozen=True)

    ratio_steps: tuple[int, ...] = (2, 3, 5, 10)
    million: int = 1_000_000


@lru_cache(maxsize=1)
def reels_constants() -> ReelsConstants:
    return ReelsConstants()
