# Copyright (C) 2026 jpkrajewski

from functools import lru_cache

from pydantic import BaseModel, ConfigDict, TypeAdapter


@lru_cache(maxsize=1)
def queued_members() -> TypeAdapter[list[bytes]]:
    return TypeAdapter(list[bytes])


class ChattingConstants(BaseModel):
    model_config = ConfigDict(frozen=True)

    agency_roles: frozenset[str] = frozenset({"agency", "agency_admin"})
    key_prefix: str = "chatting:recent:"
    due: str = "chatting:wait-rechecks"
    told: str = "chatting:wait-told:"
    telling: str = "lock:chatting:telling"
    told_ttl_s: int = 2 * 24 * 60 * 60
    margin_s: int = 1
    minute_s: int = 60
    hour_min: int = 60
    hour_s: int = minute_s * hour_min
    no_name: str = "(no name)"
    max_fans: int = 10
    minute: int = 60
    hour: int = 3600
    day: int = 24 * hour
    shared_destination: str = "shared"
    bulk_send: str = "bulk:"
    keys_max: int = 12
    name_max: int = 60


@lru_cache(maxsize=1)
def chatting_constants() -> ChattingConstants:
    return ChattingConstants()
