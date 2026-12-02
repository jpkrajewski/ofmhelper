# Copyright (C) 2026 jpkrajewski

from functools import lru_cache

from pydantic import BaseModel, ConfigDict


class ImageToolsConstants(BaseModel):
    model_config = ConfigDict(frozen=True)

    image_cache: dict[str, str] = {"Cache-Control": "private, max-age=60"}


@lru_cache(maxsize=1)
def image_tools_constants() -> ImageToolsConstants:
    return ImageToolsConstants()
