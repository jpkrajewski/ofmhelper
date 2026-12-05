# Copyright (C) 2026 jpkrajewski

from ofmhelpers.integrations.storage.constants import RECONNECT


class DriveError(Exception): ...


class FolderGoneError(DriveError): ...


class FolderTrashedError(FolderGoneError): ...


class DriveAuthError(DriveError):
    def __init__(self, message: str = RECONNECT) -> None:
        super().__init__(message)


class DriveFullError(DriveError): ...


class DriveNotSetUpError(DriveError): ...
