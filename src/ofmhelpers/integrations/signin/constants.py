# Copyright (C) 2026 jpkrajewski

from functools import lru_cache

from pydantic import BaseModel, ConfigDict


class SigninConstants(BaseModel):
    model_config = ConfigDict(frozen=True)

    issuer: str = "https://appleid.apple.com"
    secret_ttl_s: int = 300
    es256_part: int = 32
    timeout_s: int = 20
    prefix: str = "fake:"
    hosts: tuple[str, ...] = ("oauth2.googleapis.com", "appleid.apple.com")
    issuers: dict[str, str] = {
        "oauth2.googleapis.com": "https://accounts.google.com",
        "appleid.apple.com": "https://appleid.apple.com",
    }
    valid_s: int = 600
    auth_url: str = "https://accounts.google.com/o/oauth2/v2/auth"
    google_issuers: tuple[str, ...] = (
        "https://accounts.google.com",
        "accounts.google.com",
    )
    sign_in_scopes: tuple[str, ...] = ("openid", "email", "profile")
    code_ttl_s: int = 60
    subject: str = "app-owner"
    salt_bytes: int = 16
    key_bytes: int = 32
    parts: int = 6
    maxmem: int = 256 * 1024 * 1024


@lru_cache(maxsize=1)
def signin_constants() -> SigninConstants:
    return SigninConstants()
