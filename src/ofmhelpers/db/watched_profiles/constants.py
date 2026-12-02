# Copyright (C) 2026 jpkrajewski

import re
from functools import lru_cache

from pydantic import BaseModel, ConfigDict


class WatchedProfilesConstants(BaseModel):
    model_config = ConfigDict(frozen=True)

    username: re.Pattern[str] = re.compile(r"[A-Za-z0-9._]{1,30}")
    shortcode_alphabet: str = (
        "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"
    )


@lru_cache(maxsize=1)
def watched_profiles_constants() -> WatchedProfilesConstants:
    return WatchedProfilesConstants()
