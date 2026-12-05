# Copyright (C) 2026 jpkrajewski

import logging
from typing import override

from cryptography.fernet import InvalidToken
from sqlalchemy import Text
from sqlalchemy.types import TypeDecorator
lazy from sqlalchemy.engine import Dialect

from ofmhelpers.db.farm_keys.errors import FarmKeyError
from ofmhelpers.db.farm_keys.secret import FarmSecret

logger = logging.getLogger(__name__)


class FarmKeyText(TypeDecorator[str]):
    impl = Text
    cache_ok = True

    @override
    def process_bind_param(self, value: str | None, dialect: Dialect) -> str | None:
        if not value:
            return value
        return FarmSecret().fernet().encrypt(value.encode()).decode()

    @override
    def process_result_value(self, value: str | None, dialect: Dialect) -> str | None:
        if not value:
            return value
        try:
            return FarmSecret().fernet().decrypt(value.encode()).decode()
        except InvalidToken as exc:
            logger.exception("A Mac ticket key does not decrypt with the farm secret")
            msg = "A Mac ticket key does not decrypt with OFM_FARM_KEY_SECRET"
            raise FarmKeyError(msg) from exc
