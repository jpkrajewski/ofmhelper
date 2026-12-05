# Copyright (C) 2026 jpkrajewski

from functools import lru_cache

from pydantic import BaseModel, ConfigDict


class CacheConstants(BaseModel):
    model_config = ConfigDict(frozen=True)

    once_failure_ttl_s: int = 3600
    write_bucket: str = "write"
    webhook_bucket: str = "webhook_refused"


@lru_cache(maxsize=1)
def cache_constants() -> CacheConstants:
    return CacheConstants()
