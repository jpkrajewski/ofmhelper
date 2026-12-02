# Copyright (C) 2026 jpkrajewski

from functools import lru_cache

from pydantic import BaseModel, ConfigDict


class DriveFoldersConstants(BaseModel):
    model_config = ConfigDict(frozen=True)

    sync_lock_key: int = 0x0D21_5E00
    login_fk: tuple[str, ...] = (
        "drive_account_folders_login_id_fkey",
        "drive_posted_files_login_id_fkey",
    )
    va_fk: tuple[str, ...] = ("drive_va_folders_user_id_fkey",)
    folder_mime: str = "application/vnd.google-apps.folder"
    service: str = "instagram"


@lru_cache(maxsize=1)
def drive_folders_constants() -> DriveFoldersConstants:
    return DriveFoldersConstants()
