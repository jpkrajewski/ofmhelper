# Copyright (C) 2026 jpkrajewski

from functools import lru_cache

from pydantic import BaseModel, ConfigDict


class PhotosConstants(BaseModel):
    model_config = ConfigDict(frozen=True)

    most_crop: float = 0.5


@lru_cache(maxsize=1)
def photos_constants() -> PhotosConstants:
    return PhotosConstants()
