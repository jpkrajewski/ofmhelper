# Copyright (C) 2026 jpkrajewski

from functools import lru_cache

from pydantic import BaseModel, ConfigDict


class DistributionConstants(BaseModel):
    model_config = ConfigDict(frozen=True)

    no_post: str = "No such post"
    not_claimed: str = "This post is not being pinned (it was retried meanwhile)"
    no_model: str = "This file's model has no preset"
    platform: str = "pinterest"
    not_logged_in: str = (
        "Not logged in to Pinterest: log in on pinterest.com and export again"
    )
    too_big: str = "Not a cookies.txt (over 20 MB)"
    max_cookies: int = 20_000_000
    week_days: int = 7
    expiry_warn_s: int = 7 * 86400
    failing_s: int = 86400
    instagram: str = "instagram"
    cut_off: str = (
        "Cut off (the server restarted while it was being pinned); tried again"
    )
    day_s: int = 86400
    handle_prefixes: tuple[str, ...] = ("ig:", "insta:")


@lru_cache(maxsize=1)
def distribution_constants() -> DistributionConstants:
    return DistributionConstants()
