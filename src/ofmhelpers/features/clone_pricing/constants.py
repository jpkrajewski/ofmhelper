# Copyright (C) 2026 jpkrajewski

from functools import lru_cache

from pydantic import BaseModel, ConfigDict


class ClonePricingConstants(BaseModel):
    model_config = ConfigDict(frozen=True)

    default_resolution: str = "720P"


@lru_cache(maxsize=1)
def clone_pricing_constants() -> ClonePricingConstants:
    return ClonePricingConstants()
