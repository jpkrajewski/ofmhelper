# Copyright (C) 2026 jpkrajewski

import re
from functools import lru_cache

from pydantic import BaseModel, ConfigDict


class ElyumConstants(BaseModel):
    model_config = ConfigDict(frozen=True)

    accepted_suffixes: frozenset[str] = frozenset(
        {".png", ".jpg", ".jpeg", ".webp", ".mp4", ".mov", ".webm", ".mp3", ".wav"},
    )
    key_unsafe: re.Pattern[str] = re.compile(r"[^\x21-\x7e]")
    key_max: int = 255
    host: str = "api.elyum.ai"
    files_host: str = "fake-files.elyum.ai"
    files: str = "/v1/files"
    generations: str = "/v1/generations"
    provider: str = "Elyum"
    auth: frozenset[str] = frozenset({"auth", "scope"})
    no_money: frozenset[str] = frozenset(
        {"insufficient_balance", "key_cap", "member_budget", "client_budget"},
    )
    try_again: frozenset[str] = frozenset(
        {
            "concurrency",
            "rate_limited",
            "model_unavailable",
            "option_unavailable",
            "maintenance",
        },
    )
    http_auth: frozenset[int] = frozenset({401, 403})
    http_payment_required: int = 402
    http_too_many: int = 429
    refused: str = "content_refused"
    role: str = "x-role"
    default_role: str = "reference"
    file_id_prefix: str = "file_"
    cite: re.Pattern[str] = re.compile(r"@(Image|Video|Audio)(\d+)")


@lru_cache(maxsize=1)
def elyum_constants() -> ElyumConstants:
    return ElyumConstants()
