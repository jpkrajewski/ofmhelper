# Copyright (C) 2026 jpkrajewski

from functools import lru_cache

from pydantic import BaseModel, ConfigDict


class AccountConstants(BaseModel):
    model_config = ConfigDict(frozen=True)

    key_tail: int = 4
    saved_key: str = "use-saved-key"
    unknown_provider: str = "Unknown provider"
    sender: str = "telegram"
    not_set_up: str = "Telegram is not set up on this server"
    link_key: str = "telegram:link:{token}"


@lru_cache(maxsize=1)
def account_constants() -> AccountConstants:
    return AccountConstants()
