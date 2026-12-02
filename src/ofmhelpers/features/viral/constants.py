# Copyright (C) 2026 jpkrajewski

from functools import lru_cache

from pydantic import BaseModel, ConfigDict


class ViralConstants(BaseModel):
    model_config = ConfigDict(frozen=True)

    timeout_s: int = 120
    history: int = 20
    restricted: str = "restricted profile"
    start_event: str = "actor-start"
    reel_event: str = "reel"


@lru_cache(maxsize=1)
def viral_constants() -> ViralConstants:
    return ViralConstants()
