# Copyright (C) 2026 jpkrajewski

from enum import StrEnum


class ChaosFailure(StrEnum):
    MODERATION = "moderation"
    TIMEOUT = "timeout"
    DOWNLOAD = "download"
