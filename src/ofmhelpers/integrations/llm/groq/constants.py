# Copyright (C) 2026 jpkrajewski

from functools import lru_cache

from pydantic import BaseModel, ConfigDict


class GroqConstants(BaseModel):
    model_config = ConfigDict(frozen=True)

    fake_key: str = "fake-groq-key"
    host: str = "api.groq.com"
    models: frozenset[str] = frozenset(
        {
            "qwen/qwen3.8-27b",
            "meta-models/muse-spark-open",
            "openai/gpt-oss-20b",
            "openai/gpt-oss-120b",
        },
    )


@lru_cache(maxsize=1)
def groq_constants() -> GroqConstants:
    return GroqConstants()
