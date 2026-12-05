# Copyright (C) 2026 jpkrajewski

from functools import lru_cache

from pydantic import BaseModel, ConfigDict


class NotificationsConstants(BaseModel):
    model_config = ConfigDict(frozen=True)

    chats: str = "chats"
    resubscribe_s: float = 3.0
    cents: int = 100
    jobs_read: int = 50


@lru_cache(maxsize=1)
def notifications_constants() -> NotificationsConstants:
    return NotificationsConstants()
