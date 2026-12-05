# Copyright (C) 2026 jpkrajewski

from functools import lru_cache

from pydantic import BaseModel, ConfigDict


class TelegramConstants(BaseModel):
    model_config = ConfigDict(frozen=True)

    host: str = "api.telegram.org"
    fake_bot_credential: str = "123456789:AAFakeTelegramBotTokenForTheTestsX0"
    offset: str = "telegram:updates:offset"
    offset_ttl_s: int = 7 * 86400
    max_text: int = 4096
    cut: str = "…"
    gap: str = "\n\n"


@lru_cache(maxsize=1)
def telegram_constants() -> TelegramConstants:
    return TelegramConstants()
