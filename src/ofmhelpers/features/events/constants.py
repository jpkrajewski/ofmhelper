# Copyright (C) 2026 jpkrajewski

from functools import lru_cache

from pydantic import BaseModel, ConfigDict


class EventsConstants(BaseModel):
    model_config = ConfigDict(frozen=True)

    slot_s: int = 48 * 3600


@lru_cache(maxsize=1)
def events_constants() -> EventsConstants:
    return EventsConstants()
