# Copyright (C) 2026 jpkrajewski

from functools import lru_cache

from pydantic import BaseModel, ConfigDict


class CatalogConstants(BaseModel):
    model_config = ConfigDict(frozen=True)

    canvas: tuple[float, ...] = (90.0, 170.0)
    unknown: str = "#4b4b57"
    light_luma: int = 150


@lru_cache(maxsize=1)
def catalog_constants() -> CatalogConstants:
    return CatalogConstants()
