# Copyright (C) 2026 jpkrajewski

import mimetypes
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, JsonValue, model_validator

from ofmhelpers.db.documents.constants import documents_constants


def folder_url(folder_id: str) -> str:
    return f"/drive/folders/{folder_id}"


class DriveFile(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    id: str
    name: str
    mime_type: str = Field(default="", alias="mimeType")
    is_folder: bool = False
    web_view_link: str = Field(default="", alias="webViewLink")
    has_thumbnail: bool = Field(default=False, alias="hasThumbnail")
    created_time: datetime | None = Field(default=None, alias="createdTime")
    size: int | None = None
    parents: list[str] = Field(default_factory=list)
    thumbnail_link: str = Field(default="", alias="thumbnailLink")
    owned_by_me: bool = Field(default=False, alias="ownedByMe")

    @model_validator(mode="before")
    @classmethod
    def _folder_from_mime_type(cls, data: JsonValue) -> JsonValue:
        if isinstance(data, dict) and "is_folder" not in data:
            mime_type = data.get("mimeType", data.get("mime_type", ""))
            return {
                **data,
                "is_folder": mime_type == documents_constants().folder_mime,
            }
        return data

    @property
    def kind(self) -> str:
        if self.is_folder:
            return "folder"
        major = self.mime_type.split("/", 1)[0]
        if major in ("image", "video"):
            return major
        guessed, _ = mimetypes.guess_type(self.name)
        major = guessed.split("/", 1)[0] if guessed else ""
        return major if major in ("image", "video") else "file"

    @property
    def url(self) -> str:
        if self.web_view_link:
            return self.web_view_link
        if self.is_folder:
            return folder_url(self.id)
        return f"https://drive.google.com/file/d/{self.id}/view"


class AccountScan(BaseModel):
    name: str = ""
    waiting: list[DriveFile] = Field(default_factory=list)
    posted: list[DriveFile] = Field(default_factory=list)
    posted_folders: list[DriveFile] = Field(default_factory=list)
    extra_posted_folders: list[DriveFile] = Field(default_factory=list)
