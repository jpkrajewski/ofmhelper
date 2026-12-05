# Copyright (C) 2026 jpkrajewski

from functools import lru_cache

from pydantic import BaseModel, ConfigDict


class FeaturesConstants(BaseModel):
    model_config = ConfigDict(frozen=True)

    heic_extensions: frozenset[str] = frozenset({".heic", ".heif"})


@lru_cache(maxsize=1)
def features_constants() -> FeaturesConstants:
    return FeaturesConstants()
