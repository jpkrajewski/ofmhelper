# Copyright (C) 2026 jpkrajewski

from functools import lru_cache

from pydantic import BaseModel, ConfigDict


class CloneFromLinksConstants(BaseModel):
    model_config = ConfigDict(frozen=True)

    running: tuple[str, ...] = ("checking", "uploading")


@lru_cache(maxsize=1)
def clone_from_links_constants() -> CloneFromLinksConstants:
    return CloneFromLinksConstants()
