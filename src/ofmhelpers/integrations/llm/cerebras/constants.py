# Copyright (C) 2026 jpkrajewski

from functools import lru_cache

from pydantic import BaseModel, ConfigDict


class CerebrasConstants(BaseModel):
    model_config = ConfigDict(frozen=True)

    fake_key: str = "fake-cerebras-key"
    host: str = "api.cerebras.ai"
    models: frozenset[str] = frozenset({"qwen-3.8-27b", "gpt-oss-120b"})


@lru_cache(maxsize=1)
def cerebras_constants() -> CerebrasConstants:
    return CerebrasConstants()
