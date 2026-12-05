# Copyright (C) 2026 jpkrajewski

from functools import lru_cache

from pydantic import BaseModel, ConfigDict


class LinksConstants(BaseModel):
    model_config = ConfigDict(frozen=True)

    statuses: tuple[str, ...] = ("active", "disabled")
    slug_tries: int = 5


@lru_cache(maxsize=1)
def links_constants() -> LinksConstants:
    return LinksConstants()
