# Copyright (C) 2026 jpkrajewski

from functools import lru_cache

from pydantic import BaseModel, ConfigDict


class AdminConstants(BaseModel):
    model_config = ConfigDict(frozen=True)

    private: dict[str, str] = {
        "Cache-Control": "no-store",
        "Referrer-Policy": "no-referrer",
    }


@lru_cache(maxsize=1)
def admin_constants() -> AdminConstants:
    return AdminConstants()
