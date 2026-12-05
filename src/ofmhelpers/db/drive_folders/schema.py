# Copyright (C) 2026 jpkrajewski

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field

from ofmhelpers.db.documents.drive_folders import AccountScan, DriveFile, folder_url


class PostedSeen(BaseModel):
    model_config = ConfigDict(frozen=True)

    login_id: int
    folder_id: str
    files: list[DriveFile]


class UploadPick(BaseModel):
    job_id: str
    name: str
    preview_url: str
    poster_url: str | None = None
    already: list[int] = Field(default_factory=list)
    already_vas: list[int] = Field(default_factory=list)
    back_url: str = "/clone"


class UploadStatus(StrEnum):
    QUEUED = "queued"
    DONE = "done"
    FAILED = "failed"
    REMOVED = "removed"


class DriveUpload(BaseModel):
    id: int
    job_id: str
    file_index: int
    login_id: int | None = None
    va_id: int | None = None
    folder_name: str
    status: UploadStatus
    drive_url: str | None = None
    error: str | None = None


class UploadRequest(BaseModel):
    job_ids: list[str] = Field(min_length=1, max_length=200)
    login_ids: list[int] = Field(default_factory=list, max_length=50)
    va_ids: list[int] = Field(default_factory=list, max_length=50)


class UploadsQueued(BaseModel):
    queued: int
    uploads: list[DriveUpload]


class StoredFolder(BaseModel):
    login_id: int
    folder_id: str
    name: str
    posted_folder_id: str | None = None
    root_folder_id: str = ""
    scan: AccountScan | None = None
    scanned_at: float | None = None


class VaFolder(BaseModel):
    user_id: int
    folder_id: str
    name: str
    root_folder_id: str

    @property
    def url(self) -> str:
        return folder_url(self.folder_id)


class StoredFolders(BaseModel):
    folders: list[StoredFolder] = Field(default_factory=list)

    def get(self, login_id: int) -> StoredFolder | None:
        return next((f for f in self.folders if f.login_id == login_id), None)


class SyncReport(BaseModel):
    created: list[str] = Field(default_factory=list)
    adopted: list[str] = Field(default_factory=list)
    renamed: list[str] = Field(default_factory=list)
    posted_folders: list[str] = Field(default_factory=list)
    not_connected: list[str] = Field(default_factory=list)
    newly_posted: int = 0
    failed: list[str] = Field(default_factory=list)
    busy: bool = False


class UploadedToday(BaseModel):
    clone: int = 0
    manual: int = 0

    @property
    def total(self) -> int:
        return self.clone + self.manual
