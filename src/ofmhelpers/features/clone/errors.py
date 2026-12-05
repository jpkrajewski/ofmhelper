# Copyright (C) 2026 jpkrajewski

from ofmhelpers.features.refusals import ResumableError


class ExportFailedError(ResumableError):
    def __init__(self, export: str) -> None:
        super().__init__(f"Export failed ({export}): run it again")
