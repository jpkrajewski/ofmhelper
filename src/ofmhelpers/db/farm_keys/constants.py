# Copyright (C) 2026 jpkrajewski

from functools import lru_cache

from pydantic import BaseModel, ConfigDict


class FarmKeysConstants(BaseModel):
    model_config = ConfigDict(frozen=True)

    hash_purpose: bytes = b"farm-hash-v1"
    identity_purpose: bytes = b"farm-identity-v1"
    separator: str = "\x1f"


@lru_cache(maxsize=1)
def farm_keys_constants() -> FarmKeysConstants:
    return FarmKeysConstants()
