# Copyright (C) 2026 jpkrajewski

from functools import lru_cache

from pydantic import BaseModel, ConfigDict


class VideoToolsConstants(BaseModel):
    model_config = ConfigDict(frozen=True)

    prepared_cache: dict[str, str] = {"Cache-Control": "private, max-age=86400"}


@lru_cache(maxsize=1)
def video_tools_constants() -> VideoToolsConstants:
    return VideoToolsConstants()
