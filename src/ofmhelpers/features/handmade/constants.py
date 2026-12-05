# Copyright (C) 2026 jpkrajewski

from functools import lru_cache

from pydantic import BaseModel, ConfigDict


class HandmadeConstants(BaseModel):
    model_config = ConfigDict(frozen=True)

    megabyte: int = 1024 * 1024


@lru_cache(maxsize=1)
def handmade_constants() -> HandmadeConstants:
    return HandmadeConstants()
