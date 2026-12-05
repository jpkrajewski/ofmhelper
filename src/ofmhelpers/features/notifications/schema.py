# Copyright (C) 2026 jpkrajewski

from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict


class NotificationKind(StrEnum):
    INFO = "info"
    WARN = "warn"


class Notification(BaseModel):
    id: str
    event_ids: list[str]
    kind: NotificationKind = NotificationKind.INFO
    title: str
    text: str
    url: str
    at: datetime


class Notifications(BaseModel):
    items: list[Notification]


class Reader(BaseModel):
    model_config = ConfigDict(frozen=True)
    user_id: int
    chats: bool
