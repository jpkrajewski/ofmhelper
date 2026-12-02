# Copyright (C) 2026 jpkrajewski

import base64
import hashlib
import hmac
import secrets
import threading
from functools import lru_cache

from pydantic import BaseModel, ConfigDict

from ofmhelpers.config import settings
from ofmhelpers.integrations.signin.constants import signin_constants

_N, _R, _P = 2**17, 8, 1


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


@lru_cache(maxsize=1)
def _slots() -> threading.BoundedSemaphore:
    return threading.BoundedSemaphore(settings.signin.password_hash_concurrency)


def _derive(password: str, salt: bytes, n: int, r: int, p: int) -> bytes:
    with _slots():
        return hashlib.scrypt(
            password.encode(),
            salt=salt,
            n=n,
            r=r,
            p=p,
            maxmem=signin_constants().maxmem,
            dklen=signin_constants().key_bytes,
        )


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(signin_constants().salt_bytes)
    key = _derive(password, salt, _N, _R, _P)
    return f"scrypt${_N}${_R}${_P}${_b64(salt)}${_b64(key)}"


def verify_password(password: str, stored: str) -> bool:
    parts = stored.split("$")
    if len(parts) != signin_constants().parts or parts[0] != "scrypt":
        _derive(password, b"\0" * signin_constants().salt_bytes, _N, _R, _P)
        return False
    try:
        n, r, p = int(parts[1]), int(parts[2]), int(parts[3])
        salt, key = base64.b64decode(parts[4]), base64.b64decode(parts[5])
    except ValueError:  # silent: an unreadable hash verifies nothing
        return False
    return hmac.compare_digest(_derive(password, salt, n, r, p), key)


class LinkToken(BaseModel):
    model_config = ConfigDict(frozen=True)

    token: str
    token_hash: str


def new_link_token() -> LinkToken:
    token = secrets.token_urlsafe(32)
    return LinkToken(token=token, token_hash=link_hash(token))


def link_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()
