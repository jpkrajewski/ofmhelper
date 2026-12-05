# Copyright (C) 2026 jpkrajewski

from functools import lru_cache

from pydantic import BaseModel, ConfigDict


class IdempotencyKeysConstants(BaseModel):
    model_config = ConfigDict(frozen=True)

    started: str = "started"
    done: str = "done"


@lru_cache(maxsize=1)
def idempotency_keys_constants() -> IdempotencyKeysConstants:
    return IdempotencyKeysConstants()
