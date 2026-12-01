# Copyright (C) 2026 jpkrajewski

from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, JsonValue


class Outcome(StrEnum):
    NEW = "new"
    REPLAY = "replay"
    BUSY = "busy"
    ABANDONED = "abandoned"
    MISMATCH = "mismatch"


class Asked(BaseModel):
    model_config = ConfigDict(frozen=True)

    user_id: int
    key: str
    path: str
    fingerprint: str


class Held(BaseModel):
    model_config = ConfigDict(frozen=True)

    asked: Asked
    claimed_at: datetime


class Claimed(BaseModel):
    model_config = ConfigDict(frozen=True)

    outcome: Outcome
    held: Held | None = None
    response_status: int | None = None
    response_body: JsonValue = None
