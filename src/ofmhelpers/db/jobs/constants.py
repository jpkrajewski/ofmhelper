# Copyright (C) 2026 jpkrajewski

from functools import lru_cache

from pydantic import BaseModel, ConfigDict


class JobsConstants(BaseModel):
    model_config = ConfigDict(frozen=True)

    min_delete_prefix: int = 4
    session_reach_s: int = 86400


@lru_cache(maxsize=1)
def jobs_constants() -> JobsConstants:
    return JobsConstants()
