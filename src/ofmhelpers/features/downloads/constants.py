# Copyright (C) 2026 jpkrajewski

from functools import lru_cache

from pydantic import BaseModel, ConfigDict


class DownloadsConstants(BaseModel):
    model_config = ConfigDict(frozen=True)

    tasks: frozenset[str] = frozenset(
        {"download_media", "download_videos", "download_images"},
    )
    no_download: str = "No such download"
    not_here: str = "Not on this server"
    batch: int = 50
    busy: str = "Could not start the download. Try again."


@lru_cache(maxsize=1)
def downloads_constants() -> DownloadsConstants:
    return DownloadsConstants()
