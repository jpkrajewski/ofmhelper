# Copyright (C) 2026 jpkrajewski

import re
from functools import lru_cache

from pydantic import BaseModel, ConfigDict


class GDriveConstants(BaseModel):
    model_config = ConfigDict(frozen=True)

    sheet_mime: str = "application/vnd.google-apps.spreadsheet"
    folder_url: str = "https://drive.google.com/drive/folders/{}"
    google_oauth_endpoint: str = "https://oauth2.googleapis.com/token"
    file_fields: str = (
        "id, name, mimeType, webViewLink, hasThumbnail, createdTime, size"
    )
    thumb_size: re.Pattern[str] = re.compile(r"=s\d+$")
    thumb_timeout_s: int = 20
    download_timeout_s: int = 300
    upload_chunk: int = 8 * 1024 * 1024
    parents_per_query: int = 40
    scope_reasons: frozenset[str] = frozenset(
        {"insufficientPermissions", "ACCESS_TOKEN_SCOPE_INSUFFICIENT", "authError"},
    )
    full_reason: str = "storageQuotaExceeded"
    fake_bot_email: str = "drive-bot@fake.iam.gserviceaccount.com"
    default_owner: str = "owner@example.com"
    state_file: str = "drive.json"
    writes: frozenset[str] = frozenset({"create", "rename", "upload", "grant"})
    uploader: str = "uploader@example.com"
    models_sheet_mime: str = "application/vnd.google-apps.spreadsheet"
    xlsx_mime: str = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    link: tuple[str, ...] = ("http://", "https://")


@lru_cache(maxsize=1)
def gdrive_constants() -> GDriveConstants:
    return GDriveConstants()
