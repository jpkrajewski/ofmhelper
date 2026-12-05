# Copyright (C) 2026 jpkrajewski

from functools import lru_cache

from pydantic import BaseModel, ConfigDict


class DownloadsConstants(BaseModel):
    model_config = ConfigDict(frozen=True)

    thumb_cache: dict[str, str] = {
        "Cache-Control": "private, max-age=2592000, immutable",
    }


@lru_cache(maxsize=1)
def downloads_constants() -> DownloadsConstants:
    return DownloadsConstants()
