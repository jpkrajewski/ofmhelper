# Copyright (C) 2026 jpkrajewski

from functools import lru_cache

from pydantic import BaseModel, ConfigDict

RECONNECT = "Reconnect Google Drive on your Account page"


class StorageClientConstants(BaseModel):
    model_config = ConfigDict(frozen=True)

    read_only: str = (
        "read-live mode (OFM_DRIVE_READ_LIVE): writing to the live Drive is off"
    )


@lru_cache(maxsize=1)
def client_constants() -> StorageClientConstants:
    return StorageClientConstants()
