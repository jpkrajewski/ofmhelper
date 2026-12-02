# Copyright (C) 2026 jpkrajewski

from functools import lru_cache

from pydantic import BaseModel, ConfigDict


class CatalogConstants(BaseModel):
    model_config = ConfigDict(frozen=True)

    iconify: str = "https://api.iconify.design"


@lru_cache(maxsize=1)
def catalog_constants() -> CatalogConstants:
    return CatalogConstants()
