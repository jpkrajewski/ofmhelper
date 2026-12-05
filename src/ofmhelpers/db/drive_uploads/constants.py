# Copyright (C) 2026 jpkrajewski

from functools import lru_cache

from pydantic import BaseModel, ConfigDict


class DriveUploadsConstants(BaseModel):
    model_config = ConfigDict(frozen=True)

    gone_in_drive: str = "Removed in Drive"


@lru_cache(maxsize=1)
def drive_uploads_constants() -> DriveUploadsConstants:
    return DriveUploadsConstants()
