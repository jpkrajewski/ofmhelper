# Copyright (C) 2026 jpkrajewski

from functools import lru_cache

from pydantic import BaseModel, ConfigDict


class TaskHelpersConstants(BaseModel):
    model_config = ConfigDict(frozen=True)

    long_text_threshold: int = 60
    immutable: str = "private, max-age=31536000, immutable"
    removed: str = "Removed to save space: download it again"


@lru_cache(maxsize=1)
def task_helpers_constants() -> TaskHelpersConstants:
    return TaskHelpersConstants()
