# Copyright (C) 2026 jpkrajewski

from functools import lru_cache

from pydantic import BaseModel, ConfigDict


class FilesConstants(BaseModel):
    model_config = ConfigDict(frozen=True)

    default_root: str = "uploads"
    kept_out_of_uploads: tuple[str, ...] = ("backups",)
    bytes_per_unit: int = 1024
    tiles_per_page: int = 60


@lru_cache(maxsize=1)
def files_constants() -> FilesConstants:
    return FilesConstants()
