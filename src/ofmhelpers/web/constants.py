# Copyright (C) 2026 jpkrajewski

from functools import lru_cache

from pydantic import BaseModel, ConfigDict


class WebConstants(BaseModel):
    model_config = ConfigDict(frozen=True)

    message: str = "Something went wrong. Try again."
    header: str = "Idempotency-Key"
    replayed: str = "Idempotent-Replayed"
    key_max: int = 255
    file_sample: int = 64 * 1024
    raw_max: int = 64 * 1024
    too_large: str = "Answer too large to replay. The action already ran."
    no_key: str = "Send an Idempotency-Key header, one per action"
    busy: str = "This request is still being handled"
    abandoned: str = "This request did not finish. Reload the page and try again."
    crashed: str = "Something went wrong. Reload the page and try again."
    mismatch: str = "This Idempotency-Key was used for a different request"
    forms: tuple[str, ...] = (
        "multipart/form-data",
        "application/x-www-form-urlencoded",
    )
    raw: str = "__idempotent_raw__"
    nonce_key: str = "csp_nonce"


@lru_cache(maxsize=1)
def web_constants() -> WebConstants:
    return WebConstants()
