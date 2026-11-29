# Copyright (C) 2026 jpkrajewski

from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, JsonValue


def _seconds(value: datetime | float | None) -> float | None:
    if isinstance(value, datetime):
        return value.timestamp()
    return value


Moment = Annotated[float, BeforeValidator(_seconds)]


class StoredVideoPiece(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    job_id: str
    index: int
    state: str
    attempts: int = 0
    provider_task_id: str | None = None
    input_path: str | None = None
    output_path: str | None = None
    last_error: str | None = None
    next_retry_at: Moment | None = None


class StoredVideoJob(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    job_id: str
    state: str
    plan: JsonValue = None
    attempts: int = 0
    error_code: str | None = None
    error_message: str | None = None
    output_path: str | None = None
    assembled_pieces: int = 0
    next_retry_at: Moment | None = None
    lease_until: Moment | None = None
    lease_token: str | None = None
    version: int = 0
    correlation_id: str | None = None
    created_at: Moment | None = None
    updated_at: Moment | None = None
    started_at: Moment | None = None
    finished_at: Moment | None = None
    pieces: list[StoredVideoPiece] = Field(default_factory=list)
