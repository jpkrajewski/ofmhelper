# Copyright (C) 2026 jpkrajewski

from functools import lru_cache

from pydantic import BaseModel, ConfigDict


class LlmConstants(BaseModel):
    model_config = ConfigDict(frozen=True)

    min_request_s: float = 1.0
    json_only: str = (
        "Reply with one JSON object that follows this JSON Schema, nothing else:"
    )
    bad_json: str = "json_validate_failed"
    not_strict: frozenset[str] = frozenset(
        {
            "$defs",
            "default",
            "examples",
            "format",
            "maxItems",
            "maxLength",
            "minItems",
            "minLength",
            "pattern",
            "title",
        },
    )
    usage: dict[str, int] = {
        "prompt_tokens": 900,
        "completion_tokens": 60,
        "total_tokens": 960,
    }
    end_margin_s: float = 0.1
    label_pad: int = 4


@lru_cache(maxsize=1)
def llm_constants() -> LlmConstants:
    return LlmConstants()
