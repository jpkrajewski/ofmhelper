# Copyright (C) 2026 jpkrajewski

from functools import lru_cache

from pydantic import BaseModel, ConfigDict


class HiggsfieldConstants(BaseModel):
    model_config = ConfigDict(frozen=True)

    files_host: str = "fake-files.higgsfield.ai"
    denied: dict[str, str] = {"detail": "Invalid credentials"}
    upload_types: frozenset[str] = frozenset(
        {
            "image/jpeg",
            "image/png",
            "image/webp",
            "image/gif",
            "audio/wav",
            "audio/x-wav",
            "video/mp4",
        },
    )
    key_refused: int = 401
    key_disabled: int = 403
    no_balance: frozenset[int] = frozenset({402, 403})
    rate_limited: int = 429
    timed_out: int = 408
    server_error: int = 500
    submit_resent: frozenset[int] = frozenset({408, 500, 502, 503, 504})


@lru_cache(maxsize=1)
def higgsfield_constants() -> HiggsfieldConstants:
    return HiggsfieldConstants()
