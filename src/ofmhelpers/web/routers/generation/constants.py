# Copyright (C) 2026 jpkrajewski

from functools import lru_cache

from pydantic import BaseModel, ConfigDict


class GenerationConstants(BaseModel):
    model_config = ConfigDict(frozen=True)

    unbuffered: dict[str, str] = {"X-Accel-Buffering": "no"}


@lru_cache(maxsize=1)
def generation_constants() -> GenerationConstants:
    return GenerationConstants()
