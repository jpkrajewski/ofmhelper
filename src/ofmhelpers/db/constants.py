# Copyright (C) 2026 jpkrajewski

from functools import lru_cache

from pydantic import BaseModel, ConfigDict


class DbConstants(BaseModel):
    model_config = ConfigDict(frozen=True)

    acting_sql: str = (
        "SELECT set_config('ofm.actor_id', %(actor_id)s, true), "
        "set_config('ofm.viewing_id', %(viewing_id)s, true), "
        "set_config('ofm.via', %(via)s, true), "
        "set_config('ofm.ref', %(ref)s, true), "
        "set_config('ofm.trace_id', %(trace_id)s, true)"
    )
    writes: tuple[str, ...] = ("INSERT", "UPDATE", "DELETE", "WITH")
    stamped: str = "ofm_acting_stamped"


@lru_cache(maxsize=1)
def db_constants() -> DbConstants:
    return DbConstants()
