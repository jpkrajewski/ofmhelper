# Copyright (C) 2026 jpkrajewski

import logging
import time
from contextlib import contextmanager
from types import MappingProxyType
from typing import override
lazy from collections.abc import Generator

import requests
from pydantic import BaseModel, TypeAdapter, ValidationError
from redis.exceptions import LockError, RedisError

from ofmhelpers.cache.redis import get_redis
from ofmhelpers.config import settings
from ofmhelpers.integrations.apify import (
    ApifyClient,
    ApifyError,
    DatasetItem,
    RunStatus,
    by_credit,
)
from ofmhelpers.integrations.apify.instagram import (
    ApifyProfile,
    ApifyReel,
    ProfileScraperInput,
    ReelScraperInput,
)
from ofmhelpers.integrations.instagram import ProfileHandle
from ofmhelpers.integrations.instagram.models import MediaUrl
from ofmhelpers.integrations.socials.models import (
    AccountProfile,
    AccountStats,
    PostStat,
)
from ofmhelpers.integrations.socials.sources import (
    AccountSource,
    Answers,
    ScanTarget,
)

logger = logging.getLogger(__name__)

_MEDIA_URL: TypeAdapter[str] = TypeAdapter(MediaUrl)
DAY_S = 86400
_LOCK = "lock:accounts-apify"


class _Read(BaseModel):
    stats: dict[str, AccountStats]
    gave_up: set[str]


class _ReelRun(BaseModel):
    reels: dict[str, list[ApifyReel]] | None
    cost_usd: float


def profile_input(handles: list[str]) -> ProfileScraperInput:
    return ProfileScraperInput(usernames=handles)


def reel_input(handles: list[str], limit: int, days: int) -> ReelScraperInput:
    return ReelScraperInput(
        username=handles,
        results_limit=limit,
        only_posts_newer_than=f"{days} days",
    )


def parsed_items[T: BaseModel](
    items: list[DatasetItem],
    model: type[T],
    what: str,
) -> list[T]:
    found: list[T] = []
    for item in items:
        if item.failed:
            logger.info("apify %s: %s %s", what, item.error, item.url)
            continue
        try:
            found.append(item.read(model))
        except ValidationError:
            logger.warning("apify %s: unreadable item", what, exc_info=True)
    return found


def _handle_of(profile: ApifyProfile, asked: set[str]) -> str | None:
    name = profile.username.lower()
    if name in asked:
        return name
    try:
        old = ProfileHandle(username=profile.input_url).username
    except ValueError:  # silent: not a profile address
        return None
    return old if old in asked else None


def _stats(profile: ApifyProfile, reels: list[ApifyReel], now: float) -> AccountStats:
    days = settings.accounts.apify_days
    cap = settings.instagram.track_max_reels
    unique = {r.code: r for r in reels if r.posted_at is not None}
    dated = sorted(
        unique.values(),
        key=lambda r: r.posted_at.timestamp() if r.posted_at else 0,
        reverse=True,
    )
    capped = len(dated) > cap
    return AccountStats(
        profile=AccountProfile(
            handle=profile.username.lower(),
            account_id=profile.id,
            display_name=profile.full_name,
            followers=profile.followers,
            following=profile.following,
            is_private=profile.is_private,
            is_verified=profile.is_verified,
            avatar_url=_MEDIA_URL.validate_python(
                profile.avatar_url or profile.small_avatar_url,
            ),
        ),
        posts=[
            PostStat(
                id=r.code,
                url=f"https://www.instagram.com/reel/{r.code}/",
                views=r.plays,
                posted_at=r.posted_at.timestamp(),
                thumbnail_url=_MEDIA_URL.validate_python(r.thumbnail_url),
            )
            for r in dated[:cap]
            if r.posted_at is not None
        ],
        complete=False,
        since=None if capped or profile.is_private else now - days * DAY_S,
        scanned_at=now,
    )


@contextmanager
def one_apify_batch(runs: int, wait_s: float | None = None) -> Generator[bool]:
    longest = runs * (settings.accounts.apify_run_timeout_s + 60) + 60
    wait = longest if wait_s is None else wait_s
    lock = get_redis().lock(_LOCK, timeout=longest, blocking_timeout=wait)
    try:
        held = bool(lock.acquire())
    except RedisError:
        logger.warning("apify: batch lock unavailable, going ahead", exc_info=True)
        yield True
        return
    if not held:
        logger.warning(
            "apify: another batch held the lock %s s; this one goes on",
            wait,
        )
        yield False
        return
    try:
        yield True
    finally:
        try:
            lock.release()
        except RedisError, LockError:
            logger.warning("apify: batch lock not released", exc_info=True)


class ApifyInstagramSource(AccountSource):
    key = "apify"

    @override
    def scan(self, targets: list[ScanTarget]) -> Answers:
        answers = Answers()
        keys = settings.viral.api_keys
        if not targets or not keys:
            return answers
        owners: dict[str, list[str]] = {}
        for target in targets:
            owners.setdefault(target.handle, []).append(target.key)
        with one_apify_batch(2 * len(keys)) as held:
            read = (
                self._through_keys(keys, list(owners)) if held else MappingProxyType({})
            )
        for handle, stats in read.items():
            for key in owners[handle]:
                answers.stats[key] = stats
        return answers

    def _through_keys(
        self,
        keys: list[str],
        handles: list[str],
    ) -> MappingProxyType[str, AccountStats]:
        s = settings.accounts
        each = s.apify_usd_per_item * (1 + s.apify_est_reels)
        read: dict[str, AccountStats] = {}
        left = list(handles)
        for funded in by_credit(keys):
            client, credit = funded.client, funded.credit_usd
            if not left:
                break
            room = int((credit - 2 * s.apify_usd_per_run) // each)
            if room < 1:
                logger.info(
                    "apify key %s: $%.2f left, too little",
                    client.key_hint,
                    credit,
                )
                continue
            group, left = left[:room], left[room:]
            try:
                got = self._read(client, group)
            except (ApifyError, requests.RequestException) as exc:
                logger.warning(
                    "apify key %s: profile run failed on %d accounts (%s); next key",
                    client.key_hint,
                    len(group),
                    exc,
                    exc_info=True,
                )
                got = _Read(stats={}, gave_up=set())
            read.update(got.stats)
            left = [
                h for h in group if h not in got.stats and h not in got.gave_up
            ] + left
        return MappingProxyType(read)

    def _read(self, client: ApifyClient, handles: list[str]) -> _Read:
        s = settings.accounts
        now = time.time()
        asked = set(handles)
        run = client.run(
            s.apify_profile_actor,
            profile_input(handles),
            s.apify_run_timeout_s,
        )
        profiles: dict[str, ApifyProfile] = {}
        for profile in parsed_items(client.items(run), ApifyProfile, "profile"):
            handle = _handle_of(profile, asked)
            if handle is not None:
                profiles[handle] = profile
        gave_up = asked - set(profiles) if run.status == RunStatus.SUCCEEDED else set()
        public = [h for h, p in profiles.items() if not p.is_private]
        reel_run = self._reels(client, {h: profiles[h] for h in public})
        reels = reel_run.reels
        read = {
            h: _stats(p, (reels or {}).get(h, []), now)
            for h, p in profiles.items()
            if p.is_private or reels is not None
        }
        logger.info(
            "apify key %s: %d of %d accounts read, %d reels, $%.4f",
            client.key_hint,
            len(read),
            len(handles),
            sum(len(r) for r in (reels or {}).values()),
            run.cost_usd + reel_run.cost_usd,
        )
        return _Read(stats=read, gave_up=gave_up)

    @staticmethod
    def _reels(client: ApifyClient, public: dict[str, ApifyProfile]) -> _ReelRun:
        if not public:
            return _ReelRun(reels={}, cost_usd=0.0)
        s = settings.accounts
        handle_of = {p.username.lower(): h for h, p in public.items()}
        try:
            run = client.run(
                s.apify_reel_actor,
                reel_input(
                    list(handle_of),
                    settings.instagram.track_max_reels + 1,
                    s.apify_days,
                ),
                s.apify_run_timeout_s,
            )
            if run.status != RunStatus.SUCCEEDED:
                logger.warning(
                    "apify reel run %s %s: %s; its %d accounts go on",
                    run.id,
                    run.status,
                    run.status_message or "no reason given",
                    len(public),
                )
                return _ReelRun(reels=None, cost_usd=run.cost_usd)
            items = client.items(run)
        except (ApifyError, requests.RequestException) as exc:
            logger.warning(
                "apify key %s: reel run failed (%s); its %d accounts go on",
                client.key_hint,
                exc,
                len(public),
                exc_info=True,
            )
            return _ReelRun(reels=None, cost_usd=0.0)
        reels: dict[str, list[ApifyReel]] = {h: [] for h in public}
        for reel in parsed_items(items, ApifyReel, "reel"):
            handle = handle_of.get(reel.owner.lower())
            if handle is not None:
                reels[handle].append(reel)
        return _ReelRun(reels=reels, cost_usd=run.cost_usd)
