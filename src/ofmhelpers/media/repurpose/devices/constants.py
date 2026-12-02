# Copyright (C) 2026 jpkrajewski

from functools import lru_cache

from pydantic import BaseModel, ConfigDict


class DevicesConstants(BaseModel):
    model_config = ConfigDict(frozen=True)

    max_drop: float = 0.1
    same_rate: float = 0.01
    ntsc_tolerance: float = 0.5
    fallback_fps: str = "30"


@lru_cache(maxsize=1)
def devices_constants() -> DevicesConstants:
    return DevicesConstants()
