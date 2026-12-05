# Copyright (C) 2026 jpkrajewski

from functools import lru_cache

from pydantic import BaseModel, ConfigDict


class DevicesConstants(BaseModel):
    model_config = ConfigDict(frozen=True)

    thousand: int = 1_000
    million: int = 1_000_000


@lru_cache(maxsize=1)
def devices_constants() -> DevicesConstants:
    return DevicesConstants()
