# Copyright (C) 2026 jpkrajewski

import base64
import secrets

from pydantic import SecretStr

from ofmhelpers.db.farm_keys.secret import FarmSecret
from ofmhelpers.features.farm.constants import farm_constants


def keyed_hash(value: str) -> str:
    return FarmSecret().digest(value)


def new_secret(size: int) -> str:
    return secrets.token_urlsafe(size)


def new_ticket_key() -> SecretStr:
    return SecretStr(encode(secrets.token_bytes(farm_constants().token_bytes)))


def encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def decode(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))
