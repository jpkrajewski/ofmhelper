# Copyright (C) 2026 jpkrajewski

from functools import lru_cache

from pydantic import BaseModel, ConfigDict


class ThreadsConstants(BaseModel):
    model_config = ConfigDict(frozen=True)

    no_folder: str = "No such account folder"
    no_reel: str = "No such reel"
    no_picture: str = "No such picture"
    start_lock_s: int = 10


@lru_cache(maxsize=1)
def threads_constants() -> ThreadsConstants:
    return ThreadsConstants()
