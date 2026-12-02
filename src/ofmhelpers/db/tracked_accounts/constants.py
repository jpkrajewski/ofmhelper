# Copyright (C) 2026 jpkrajewski

from functools import lru_cache

from pydantic import BaseModel, ConfigDict


class TrackedAccountsConstants(BaseModel):
    model_config = ConfigDict(frozen=True)

    no_creator: str = "(none)"
    chart_raw_max_days: int = 2
    chart_max_ticks: int = 5
    chart_pad: float = 0.08
    chart_max_x_labels: int = 8
    day_s: int = 86400


@lru_cache(maxsize=1)
def tracked_accounts_constants() -> TrackedAccountsConstants:
    return TrackedAccountsConstants()
