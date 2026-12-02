# Copyright (C) 2026 jpkrajewski

from functools import lru_cache

from pydantic import BaseModel, ConfigDict


class DistributionConstants(BaseModel):
    model_config = ConfigDict(frozen=True)

    final: int = 1_000_000
    description_max: int = 500


@lru_cache(maxsize=1)
def distribution_constants() -> DistributionConstants:
    return DistributionConstants()
