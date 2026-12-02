# Copyright (C) 2026 jpkrajewski

from functools import lru_cache

from pydantic import BaseModel, ConfigDict


class SigninConstants(BaseModel):
    model_config = ConfigDict(frozen=True)

    dead_link: str = "This link is used, expired or wrong. Ask an admin for a new one."
    too_many: str = "Too many failed attempts. Try again later."
    state_cookie: str = "ofm_signin"
    cookie_path: str = "/auth/"
    space: int = 0x20
    verifier_key: str = "signin:verifier:{state}"


@lru_cache(maxsize=1)
def signin_constants() -> SigninConstants:
    return SigninConstants()
