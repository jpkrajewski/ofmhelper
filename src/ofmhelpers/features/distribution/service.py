# Copyright (C) 2026 jpkrajewski

import datetime as dt
import logging
import time
from typing import TYPE_CHECKING, BinaryIO

from pydantic import BaseModel, Field, SkipValidation

from ofmhelpers.config import settings
from ofmhelpers.db.distribution import store
from ofmhelpers.db.self_links import store as self_links
from ofmhelpers.db.short_links.schema import SelfTotals
from ofmhelpers.features.distribution import sweep
from ofmhelpers.features.distribution.constants import distribution_constants
from ofmhelpers.features.distribution.presets import presets_of
from ofmhelpers.features.refusals import RefusedError
from ofmhelpers.integrations.errors import CookieFileError
from ofmhelpers.integrations.pinterest import (
    PinterestClient,
    PinterestError,
    only_pinterest,
    session_expires_at,
)
lazy from ofmhelpers.features.storage.service import StorageService

if TYPE_CHECKING:
    from ofmhelpers.db.distribution.schema import Channel, PostCounts

logger = logging.getLogger(__name__)
FAILED = "Something went wrong with this file"


class Upload(BaseModel, arbitrary_types_allowed=True):
    name: str
    file: SkipValidation[BinaryIO]


class Added(BaseModel):
    file: str
    account: str = ""
    queued: int = 0
    error: str | None = None


class Health(BaseModel):
    ok: bool
    headline: str
    problems: list[str] = Field(default_factory=list)
    last_pin_at: float | None = None


class DistributionPage(BaseModel):
    health: Health
    pinned_today: int
    clicks_today: SelfTotals
    clicks_week: SelfTotals
    working: int
    accounts: int
    models: int
    added: list[Added] = Field(default_factory=list)
    error: str | None = None


def _names(channels: list[Channel]) -> str:
    return ", ".join(f"@{c.account_name}" for c in channels)


def _stopped(channels: list[Channel]) -> list[Channel]:
    found = []
    for channel in channels:
        if channel.error:
            found.append(channel)
    return found


def _waiting(channels: list[Channel], now: float) -> list[Channel]:
    found = []
    for channel in channels:
        if channel.resume_at is not None and channel.resume_at > now:
            found.append(channel)
    return found


def _running(channels: list[Channel]) -> list[Channel]:
    found = []
    for channel in channels:
        if not channel.error and not channel.paused:
            found.append(channel)
    return found


def _empty(running: list[Channel], counts: dict[int, PostCounts]) -> list[Channel]:
    found = []
    for channel in running:
        if counts[channel.id].queued == 0:
            found.append(channel)
    return found


def _expiring(running: list[Channel], soon: float) -> list[Channel]:
    found = []
    for channel in running:
        if channel.cookies_expire_at is not None and channel.cookies_expire_at < soon:
            found.append(channel)
    return found


def _problems(
    *,
    stopped: list[Channel],
    waiting: list[Channel],
    empty: list[Channel],
    expiring: list[Channel],
) -> list[str]:
    problems = []
    if stopped:
        problems.append(f"Need new cookies (logged out): {_names(stopped)}")
    if waiting:
        problems.append(
            f"Rate limited by Pinterest, waiting on their own: {_names(waiting)}",
        )
    if empty:
        problems.append(f"Nothing left to pin (add reels to POSTED): {_names(empty)}")
    if expiring:
        problems.append(
            f"Cookies expire within 7 days, upload new ones: {_names(expiring)}",
        )
    return problems


def _health(channels: list[Channel], counts: dict[int, PostCounts]) -> Health:
    now = time.time()
    if not channels:
        return Health(
            ok=False,
            headline="No Pinterest accounts yet: upload their cookies",
        )
    stopped = _stopped(channels)
    running = _running(channels)
    empty = _empty(running, counts)
    expiring = _expiring(running, now + distribution_constants().expiry_warn_s)
    problems = _problems(
        stopped=stopped,
        waiting=_waiting(channels, now),
        empty=empty,
        expiring=expiring,
    )
    by_id = {}
    for running_channel in running:
        by_id[running_channel.id] = running_channel
    problems.extend(
        f"Every pin failed in the last 24 h: @{by_id[bad.channel_id].account_name}"
        f" ({bad.error[:120]})"
        for bad in store.repository().failing(
            list(by_id),
            distribution_constants().failing_s,
        )
    )
    if not settings.distribution.scheduled(production=settings.infra.production):
        problems.append("Pins go out by themselves on the live server only, not here")
    items = []
    for channel in channels:
        items.append(channel.id)
    last = store.repository().last_published(items)
    if not running:
        headline = "Not pinning: every account is stopped"
    else:
        headline = f"Working: {len(running)} of {len(channels)} accounts pinning"
    return Health(
        ok=bool(running) and not stopped and not empty and not expiring,
        headline=headline,
        problems=problems,
        last_pin_at=last,
    )


class Distribution:
    def __init__(self, *, uid: int, scope: int, storage: StorageService) -> None:
        self.uid = uid
        self.scope = scope
        self.storage = storage

    def page(
        self,
        added: list[Added] | None = None,
        error: str | None = None,
    ) -> DistributionPage:
        repo = store.repository()
        channels = repo.channels_of(self.scope)
        counts = {}
        for channel in channels:
            counts[channel.id] = repo.counts(channel.id)
        links = []
        for model_link in repo.model_links(self.scope):
            links.append(model_link.link_id)
        today = dt.datetime.now(dt.UTC).date()
        week = today - dt.timedelta(days=distribution_constants().week_days - 1)
        return DistributionPage(
            health=_health(channels, counts),
            pinned_today=sum(c.today for c in counts.values()),
            clicks_today=self_links.totals(links, today, today),
            clicks_week=self_links.totals(links, week, today),
            working=sum(1 for c in channels if not c.error and not c.paused),
            accounts=len(channels),
            models=len(presets_of(self.scope)),
            added=added or [],
            error=error,
        )

    def add(self, uploads: list[Upload]) -> list[Added]:
        added = []
        for upload in uploads:
            added.append(self._add_one(upload))
        repo = store.repository()
        new = []
        for each_c in repo.channels_of(self.scope):
            unique_accounts = set()
            for added_item in added:
                unique_accounts.add(added_item.account)
            if each_c.account_name in unique_accounts:
                new.append(each_c)
        if new:
            sweep.fill_many(self.storage, new)
        queued = {}
        for new_item in new:
            queued[new_item.account_name] = repo.counts(new_item.id).queued
        for item in added:
            item.queued = queued.get(item.account, 0)
        return added

    def _add_one(self, upload: Upload) -> Added:
        try:
            return self._connect(upload)
        except (RefusedError, PinterestError, CookieFileError) as exc:
            logger.warning(
                "distribution: %s not added: %s",
                upload.name,
                exc,
                exc_info=True,
            )
            return Added(file=upload.name, error=str(exc))
        except Exception:
            logger.exception("distribution: adding %s failed", upload.name)
            return Added(file=upload.name, error=FAILED)

    def _connect(self, upload: Upload) -> Added:
        raw = upload.file.read(distribution_constants().max_cookies + 1)
        if len(raw) > distribution_constants().max_cookies:
            raise RefusedError(distribution_constants().too_big)
        cookies = only_pinterest(raw.decode("utf-8", errors="replace"))
        client = PinterestClient(cookies)
        if not client.signed_in:
            raise RefusedError(distribution_constants().not_logged_in)
        account = client.me()
        store.repository().connect(
            self.scope,
            distribution_constants().platform,
            account.username,
            cookies,
            session_expires_at(cookies),
        )
        logger.info("distribution: @%s added", account.username)
        return Added(file=upload.name, account=account.username)
