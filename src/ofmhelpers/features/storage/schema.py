# Copyright (C) 2026 jpkrajewski

from pathlib import Path

from pydantic import BaseModel, ConfigDict


class MoveStarted(BaseModel):
    job_id: str


class PostingWindow(BaseModel):
    start: float
    end: float
    open: bool


class Source(BaseModel):
    task: str
    files_prefix: str
    page: str


class DriveSpace(BaseModel):
    free_text: str = ""
    free_mb: int | None = None
    low: bool = False
    reconnect: bool = False
    folder_url: str
    buy_url: str


class _Creators(BaseModel):
    model_config = ConfigDict(frozen=True)
    by_handle: dict[str, str]

    def of(self, handle: str) -> str | None:
        return self.by_handle.get(handle)


class _UploadFile(BaseModel):
    model_config = ConfigDict(frozen=True)
    index: int
    path: Path


class JobFile(BaseModel):
    model_config = ConfigDict(frozen=True)
    job_id: str
    index: int


class _AccountFolder(BaseModel):
    model_config = ConfigDict(frozen=True)
    folder_id: str
    kept: bool


class _RootListing(BaseModel):
    model_config = ConfigDict(frozen=True)
    names: dict[str, str]
