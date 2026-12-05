# Copyright (C) 2026 jpkrajewski

from functools import lru_cache

from pydantic import BaseModel, ConfigDict


class CookiesConstants(BaseModel):
    model_config = ConfigDict(frozen=True)

    notes: dict[str, str] = {
        "uploaded": "Cookies saved. Your accounts "
        "synced without a login are syncing again.",
        "removed": "Cookies removed. Your downloads and scans now run logged out.",
    }


@lru_cache(maxsize=1)
def cookies_constants() -> CookiesConstants:
    return CookiesConstants()
