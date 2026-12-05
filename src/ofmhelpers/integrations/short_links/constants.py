# Copyright (C) 2026 jpkrajewski

from functools import lru_cache

from pydantic import BaseModel, ConfigDict


class ShortLinksConstants(BaseModel):
    model_config = ConfigDict(frozen=True)

    oopsie_fake_key: str = "gmp_live_fake"
    bouncy_fake_key: str = "bcy_live_pk_fake"


@lru_cache(maxsize=1)
def short_links_constants() -> ShortLinksConstants:
    return ShortLinksConstants()
