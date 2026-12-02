# Copyright (C) 2026 jpkrajewski

from functools import lru_cache

from pydantic import BaseModel, ConfigDict


class CloneAiChecksConstants(BaseModel):
    model_config = ConfigDict(frozen=True)

    check_failed: str = "AI check failed"


@lru_cache(maxsize=1)
def clone_ai_checks_constants() -> CloneAiChecksConstants:
    return CloneAiChecksConstants()
