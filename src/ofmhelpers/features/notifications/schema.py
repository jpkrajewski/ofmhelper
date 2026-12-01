# Copyright (C) 2026 jpkrajewski

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict


class Notification(BaseModel):
    id: str
    event_ids: list[str]
    kind: Literal["info", "warn"] = "info"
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
