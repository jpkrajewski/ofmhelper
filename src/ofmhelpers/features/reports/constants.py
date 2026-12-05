# Copyright (C) 2026 jpkrajewski

from functools import lru_cache

from pydantic import BaseModel, ConfigDict


class ReportsConstants(BaseModel):
    model_config = ConfigDict(frozen=True)

    sender: str = "telegram"
    next_read_s: float = 1.0
    after_failure_s: float = 20.0
    failed_key: str = "reports:daily:failed"
    failed_s: int = 1800
    max_links: int = 10
    no_model: str = "No model"
    none: str = "—"
    thousand: int = 1000
    million: int = 1_000_000
    precise_below: int = 10
    dollar: int = 100
    whole_from_cents: int = 100 * dollar
    hours: int = 24
    day: int = 86400


@lru_cache(maxsize=1)
def reports_constants() -> ReportsConstants:
    return ReportsConstants()
