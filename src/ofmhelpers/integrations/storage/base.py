# Copyright (C) 2026 jpkrajewski

from abc import ABC, abstractmethod
lazy from pathlib import Path

lazy from ofmhelpers.db.drive_folders.schema import DriveFile
lazy from ofmhelpers.integrations.storage.models import (
    DriveDownload,
    DriveFolder,
    DriveListing,
    DriveSheet,
    DriveStorage,
    DriveThumb,
)


class DriveError(Exception): ...


class FolderGoneError(DriveError): ...


class FolderTrashedError(FolderGoneError): ...


RECONNECT = "Reconnect Google Drive on your Account page"


class DriveAuthError(DriveError):
    def __init__(self, message: str = RECONNECT) -> None:
        super().__init__(message)


class DriveFullError(DriveError): ...


class DriveNotSetUpError(DriveError): ...


class StorageClient(ABC):
    @abstractmethod
    def folder(self, folder_id: str) -> DriveFolder: ...

    @abstractmethod
    def children(
        self,
        parent_id: str,
        *,
        folders_only: bool = False,
    ) -> list[DriveFile]: ...

    @abstractmethod
    def children_of(self, parent_ids: list[str]) -> DriveListing: ...

    @abstractmethod
    def find_folder(self, parent_id: str, name: str) -> DriveFolder | None: ...

    @abstractmethod
    def create_folder(self, parent_id: str, name: str) -> DriveFolder: ...

    @abstractmethod
    def ensure_folder(self, parent_id: str, name: str) -> DriveFolder: ...

    @abstractmethod
    def rename(self, folder_id: str, name: str) -> DriveFolder: ...

    @abstractmethod
    def file(self, file_id: str) -> DriveFile: ...

    @abstractmethod
    def find_file(self, parent_id: str, name: str) -> DriveFile | None: ...

    @abstractmethod
    def sheet(self, file_id: str) -> DriveSheet: ...

    @abstractmethod
    def find_sheet(self, parent_id: str, name: str) -> DriveFile | None: ...

    @abstractmethod
    def create_sheet(self, parent_id: str, name: str, content: bytes) -> DriveFile: ...

    @abstractmethod
    def thumbnail(self, item: DriveFile, px: int) -> DriveThumb | None: ...

    @abstractmethod
    def download(self, file_id: str) -> DriveDownload: ...

    @abstractmethod
    def upload(
        self,
        parent_id: str,
        path: Path,
        name: str,
        mime_type: str,
    ) -> DriveFile: ...

    @abstractmethod
    def web_url(self, item_id: str) -> str: ...

    @abstractmethod
    def trash_file(self, item_id: str) -> None: ...

    @abstractmethod
    def storage(self) -> DriveStorage: ...
