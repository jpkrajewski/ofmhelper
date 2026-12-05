# Copyright (C) 2026 jpkrajewski

from functools import lru_cache

from pydantic import BaseModel, ConfigDict


class DocumentsConstants(BaseModel):
    model_config = ConfigDict(frozen=True)

    folder_mime: str = "application/vnd.google-apps.folder"


@lru_cache(maxsize=1)
def documents_constants() -> DocumentsConstants:
    return DocumentsConstants()
