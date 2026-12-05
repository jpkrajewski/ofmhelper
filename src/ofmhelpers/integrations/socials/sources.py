# Copyright (C) 2026 jpkrajewski

import logging
from abc import ABC, abstractmethod
from typing import ClassVar, override

from pydantic import BaseModel, Field

from ofmhelpers.integrations.socials.models import AccountStats

logger = logging.getLogger(__name__)


class ScanTarget(BaseModel):
    key: str
    handle: str
    cookies: str | None = Field(default=None, repr=False)


class Refusal(BaseModel):
    message: str
    reached: bool = True


class Answers(BaseModel):
    stats: dict[str, AccountStats] = Field(default_factory=dict)
    refusals: dict[str, Refusal] = Field(default_factory=dict)


class AccountRead(ABC):
    @abstractmethod
    def read(self, key: str, stats: AccountStats) -> None: ...


class AccountSource(ABC):
    key: ClassVar[str]

    @abstractmethod
    def scan(self, targets: list[ScanTarget]) -> Answers: ...


class SavingSource(AccountSource):
    @abstractmethod
    def scan_saving(
        self,
        targets: list[ScanTarget],
        landed: AccountRead,
    ) -> Answers: ...


class _Saver(AccountRead):
    def __init__(
        self,
        source: str,
        found: Answers,
        on_read: AccountRead,
        saved: set[str],
    ) -> None:
        self._source = source
        self._found = found
        self._on_read = on_read
        self._saved = saved

    @override
    def read(self, key: str, stats: AccountStats) -> None:
        read = stats.model_copy()
        read.source = self._source
        self._found.stats[key] = read
        self._saved.add(key)
        try:
            self._on_read.read(key, read)
        except Exception:
            logger.exception("saving %s's read of %s failed", self._source, key)


def _unread(targets: list[ScanTarget], found: Answers) -> list[ScanTarget]:
    unread = []
    for target in targets:
        if target.key not in found.stats:
            unread.append(target)
    return unread


def _scan(source: AccountSource, left: list[ScanTarget], save: AccountRead) -> Answers:
    if isinstance(source, SavingSource):
        return source.scan_saving(left, save)
    return source.scan(left)


def scan_through(
    sources: list[AccountSource],
    targets: list[ScanTarget],
    on_read: AccountRead,
) -> Answers:
    found = Answers()
    left = list(targets)
    for source in sources:
        if not left:
            break
        saved: set[str] = set()
        save = _Saver(source.key, found, on_read, saved)
        try:
            answers = _scan(source, left, save)
        except Exception:
            logger.exception("%s source failed on %d accounts", source.key, len(left))
            left = _unread(left, found)
            continue
        for key, stats in answers.stats.items():
            if key not in saved:
                save.read(key, stats)
        for key, refusal in answers.refusals.items():
            if refusal.reached or key not in found.refusals:
                found.refusals[key] = refusal
        left = _unread(left, found)
        logger.info(
            "%s source read %d accounts, %d left",
            source.key,
            len(answers.stats),
            len(left),
        )
    unanswered = {}
    for key, refusal in found.refusals.items():
        if key not in found.stats:
            unanswered[key] = refusal
    found.refusals = unanswered
    return found
