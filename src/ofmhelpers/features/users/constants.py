# Copyright (C) 2026 jpkrajewski

from functools import lru_cache

from pydantic import BaseModel, ConfigDict


class UsersConstants(BaseModel):
    model_config = ConfigDict(frozen=True)

    no_user: str = "No such user"


@lru_cache(maxsize=1)
def users_constants() -> UsersConstants:
    return UsersConstants()
