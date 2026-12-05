# Copyright (C) 2026 jpkrajewski

from functools import lru_cache

from pydantic import BaseModel, ConfigDict


class StackedConstants(BaseModel):
    model_config = ConfigDict(frozen=True)

    host: str = "api.stacked.com"
    prefix: str = "/external-service/v1/"
    other_creator: str = "user_fake_other"
    agency: str = "agency_fake"
    start_ms: int = 1_790_000_000_000
    max_page: int = 100
    default_page: int = 50
    ms_per_s: int = 1000
    message_created: str = "message.created"
    message_deleted: str = "message.deleted"
    mass_message_completed: str = "mass_message.completed"

    @property
    def events(self) -> list[str]:
        return [
            self.message_created,
            self.message_deleted,
            self.mass_message_completed,
        ]


@lru_cache(maxsize=1)
def stacked_constants() -> StackedConstants:
    return StackedConstants()
