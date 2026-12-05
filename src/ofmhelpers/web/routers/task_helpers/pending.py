# Copyright (C) 2026 jpkrajewski

from abc import ABC, abstractmethod
from typing import override

from ofmhelpers.db.jobs.schema import Job


class PendingText(ABC):
    def shown(self, job: Job) -> str:
        try:
            return self.text(job)
        except KeyError:  # silent: a job of an older release: plain wording
            return "Working…"

    @abstractmethod
    def text(self, job: Job) -> str: ...


class FixedText(PendingText):
    def __init__(self, wording: str) -> None:
        self._wording = wording

    @override
    def text(self, job: Job) -> str:
        return self._wording


class ParamCount(PendingText):
    def __init__(self, wording: str, param: str) -> None:
        self._wording = wording
        self._param = param

    @override
    def text(self, job: Job) -> str:
        return self._wording.format(len(job.params[self._param]))


class ParamValue(PendingText):
    def __init__(self, wording: str, param: str) -> None:
        self._wording = wording
        self._param = param

    @override
    def text(self, job: Job) -> str:
        return self._wording.format(job.params[self._param])
