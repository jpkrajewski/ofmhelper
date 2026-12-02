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
from ofmhelpers.integrations.socials.platforms.constants import platforms_constants
from ofmhelpers.integrations.socials.sources import (
    AccountSource,
    Answers,
    ScanTarget,
)

logger = logging.getLogger(__name__)

_MEDIA_URL: TypeAdapter[str] = TypeAdapter(MediaUrl)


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
    unique = {}
    for reel in reels:
        if reel.posted_at is not None:
            unique[reel.code] = reel
    dated = sorted(
        unique.values(),
        key=lambda unique_item: (
            unique_item.posted_at.timestamp() if unique_item.posted_at else 0
        ),
        reverse=True,
    )
    capped = len(dated) > cap
    posts = []
    for dated_item in dated[:cap]:
        if dated_item.posted_at is not None:
            posts.append(
                PostStat(
                    id=dated_item.code,
                    url=f"https://www.instagram.com/reel/{dated_item.code}/",
                    views=dated_item.plays,
                    posted_at=dated_item.posted_at.timestamp(),
                    thumbnail_url=_MEDIA_URL.validate_python(dated_item.thumbnail_url),
                ),
            )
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
        posts=posts,
        complete=False,
        since=None
        if capped or profile.is_private
        else now - days * platforms_constants().day_s,
        scanned_at=now,
    )


@contextmanager
def one_apify_batch(runs: int, wait_s: float | None = None) -> Generator[bool]:
    longest = runs * (settings.accounts.apify_run_timeout_s + 60) + 60
    wait = longest if wait_s is None else wait_s
    lock = get_redis().lock(
        platforms_constants().lock,
        timeout=longest,
        blocking_timeout=wait,
    )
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
        accounts = settings.accounts
        each = accounts.apify_usd_per_item * (1 + accounts.apify_est_reels)
        read: dict[str, AccountStats] = {}
        left = list(handles)
        for funded in by_credit(keys):
            client, credit = funded.client, funded.credit_usd
            if not left:
                break
            room = int((credit - 2 * accounts.apify_usd_per_run) // each)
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
            items_2 = []
            for group_item in group:
                if group_item not in got.stats and group_item not in got.gave_up:
                    items_2.append(group_item)
            left = items_2 + left
        return MappingProxyType(read)

    def _read(self, client: ApifyClient, handles: list[str]) -> _Read:
        accounts = settings.accounts
        now = time.time()
        asked = set(handles)
        run = client.run(
            accounts.apify_profile_actor,
            profile_input(handles),
            accounts.apify_run_timeout_s,
        )
        profiles: dict[str, ApifyProfile] = {}
        for profile in parsed_items(client.items(run), ApifyProfile, "profile"):
            handle = _handle_of(profile, asked)
            if handle is not None:
                profiles[handle] = profile
        gave_up = asked - set(profiles) if run.status == RunStatus.SUCCEEDED else set()
        public = []
        for each_h, each_p in profiles.items():
            if not each_p.is_private:
                public.append(each_h)
        mapping = {}
        for public_item in public:
            mapping[public_item] = profiles[public_item]
        reel_run = self._reels(client, mapping)
        reels = reel_run.reels
        read = {}
        for each_h_2, each_p_2 in profiles.items():
            if each_p_2.is_private or reels is not None:
                read[each_h_2] = _stats(each_p_2, (reels or {}).get(each_h_2, []), now)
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
        accounts = settings.accounts
        handle_of = {}
        for each_h, p in public.items():
            handle_of[p.username.lower()] = each_h
        try:
            run = client.run(
                accounts.apify_reel_actor,
                reel_input(
                    list(handle_of),
                    settings.instagram.track_max_reels + 1,
                    accounts.apify_days,
                ),
                accounts.apify_run_timeout_s,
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
        reels: dict[str, list[ApifyReel]] = {}
        for public_item in public:
            reels[public_item] = []
        for reel in parsed_items(items, ApifyReel, "reel"):
            handle = handle_of.get(reel.owner.lower())
            if handle is not None:
                reels[handle].append(reel)
        return _ReelRun(reels=reels, cost_usd=run.cost_usd)
