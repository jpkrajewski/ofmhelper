# Copyright (C) 2026 jpkrajewski

from functools import lru_cache

from pydantic import BaseModel, ConfigDict


class RoutersConstants(BaseModel):
    model_config = ConfigDict(frozen=True)

    thanks: str = "/?applied=1"
    va_login_path: str = "/login/va"
    notes: dict[str, tuple[str, ...]] = {
        "connected": ("Fanvue connected.", "ok"),
        "failed": ("Could not connect Fanvue. Try again.", "fail"),
    }
    max_checked: int = 50


@lru_cache(maxsize=1)
def routers_constants() -> RoutersConstants:
    return RoutersConstants()
