# Copyright (C) 2026 jpkrajewski

import hashlib
import hmac
from functools import lru_cache

from cryptography.fernet import Fernet

from ofmhelpers.config import settings
from ofmhelpers.db.farm_keys.constants import farm_keys_constants
from ofmhelpers.db.farm_keys.errors import FarmKeyError


@lru_cache(maxsize=2)
def _fernet(secret: str) -> Fernet:
    try:
        return Fernet(secret)
    except ValueError as exc:
        msg = "OFM_FARM_KEY_SECRET is not a valid Fernet key"
        raise FarmKeyError(msg) from exc


class FarmSecret:
    def _secret(self) -> str:
        secret = settings.farm.key_secret
        if secret is None:
            msg = "OFM_FARM_KEY_SECRET is not set: farm secrets cannot be read here"
            raise FarmKeyError(msg)
        return secret.get_secret_value()

    def fernet(self) -> Fernet:
        return _fernet(self._secret())

    def digest(self, value: str) -> str:
        return self._mac(farm_keys_constants().hash_purpose, value)

    def sign_identity(self, parts: list[str]) -> str:
        constants = farm_keys_constants()
        joined = constants.separator.join(parts)
        return self._mac(constants.identity_purpose, joined)

    def identity_valid(self, parts: list[str], signature: str) -> bool:
        return hmac.compare_digest(self.sign_identity(parts), signature)

    def _mac(self, purpose: bytes, value: str) -> str:
        secret = self._secret().encode()
        key = hmac.new(secret, purpose, hashlib.sha256).digest()
        return hmac.new(key, value.encode(), hashlib.sha256).hexdigest()
