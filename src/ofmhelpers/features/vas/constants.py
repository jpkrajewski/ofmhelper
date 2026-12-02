# Copyright (C) 2026 jpkrajewski

from functools import lru_cache

from pydantic import BaseModel, ConfigDict


class VasConstants(BaseModel):
    model_config = ConfigDict(frozen=True)

    page: str = "/vas"
    resolution: str = "720P"
    sources: int = 200
    hour: float = 3600.0
    week_days: int = 7
    reel_tasks: frozenset[str] = frozenset({"clone", "clone_long"})
    none: str = "—"


@lru_cache(maxsize=1)
def vas_constants() -> VasConstants:
    return VasConstants()
