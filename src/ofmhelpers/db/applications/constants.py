# Copyright (C) 2026 jpkrajewski

import re
from functools import lru_cache

from pydantic import BaseModel, ConfigDict


class ApplicationsConstants(BaseModel):
    model_config = ConfigDict(frozen=True)

    link: re.Pattern[str] = re.compile(
        r"https?://|www\.|\[/?url|<a\s|\[/?link",
        re.IGNORECASE,
    )
    telegram: re.Pattern[str] = re.compile(r"@?[A-Za-z][A-Za-z0-9_]{4,31}")
    instagram: re.Pattern[str] = re.compile(r"@?[A-Za-z0-9._]{1,30}")
    phone: re.Pattern[str] = re.compile(r"\+?[\d\s().-]{7,25}")
    max_goals: int = 2000
    max_name: int = 60
    max_phone_digits: int = 20


@lru_cache(maxsize=1)
def applications_constants() -> ApplicationsConstants:
    return ApplicationsConstants()
