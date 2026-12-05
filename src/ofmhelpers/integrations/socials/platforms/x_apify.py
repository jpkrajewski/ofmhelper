# Copyright (C) 2026 jpkrajewski

import logging
import time
from typing import override

from pydantic import BaseModel, ConfigDict

from ofmhelpers.config import settings
from ofmhelpers.integrations.apify import (
    ApifyClient,
    ApifyCreditError,
    RunStatus,
    by_credit,
)
from ofmhelpers.integrations.apify.constants import apify_constants
from ofmhelpers.integrations.apify.x import (
    ApifyTweet,
    ApifyTweetAuthor,
    TweetSearchInput,
)
from ofmhelpers.integrations.socials.models import (
    AccountProfile,
    AccountStats,
    PostStat,
)
from ofmhelpers.integrations.socials.platforms.constants import platforms_constants
from ofmhelpers.integrations.socials.platforms.instagram_apify import (
    one_apify_batch,
    parsed_items,
)
from ofmhelpers.integrations.socials.sources import (
    AccountRead,
    Answers,
    SavingSource,
    ScanTarget,
)

logger = logging.getLogger(__name__)


class _Unsaved(AccountRead):
    @override
    def read(self, key: str, stats: AccountStats) -> None:
        return None


class _Landing(AccountRead):
    def __init__(
        self,
        targets: list[ScanTarget],
        answers: Answers,
        landed: AccountRead,
    ) -> None:
        self._owners: dict[str, list[str]] = {}
        for target in targets:
            self._owners.setdefault(target.handle, []).append(target.key)
        self._answers = answers
        self._landed = landed

    def handles(self) -> list[str]:
        return list(self._owners)

    @override
    def read(self, key: str, stats: AccountStats) -> None:
        for owner in self._owners[key]:
            self._answers.stats[owner] = stats
            self._landed.read(owner, stats)


def tweet_input(handle: str, since: float) -> TweetSearchInput:
    return TweetSearchInput(
        author=handle,
        since_time=str(int(since)),
        max_items=settings.accounts.apify_x_max_items,
    )


class _Window(BaseModel):
    model_config = ConfigDict(frozen=True)

    since: float
    now: float
    capped: bool


def _stats(
    handle: str,
    author: ApifyTweetAuthor,
    tweets: list[ApifyTweet],
    window: _Window,
) -> AccountStats:
    unique = {}
    for tweet in tweets:
        unique[tweet.id] = tweet
    posts = []
    for unique_item in unique.values():
        if unique_item.created_at is not None:
            posts.append(
                PostStat(
                    id=unique_item.id,
                    url=f"https://x.com/{handle}/status/{unique_item.id}",
                    views=unique_item.views or 0,
                    posted_at=unique_item.created_at.timestamp(),
                    thumbnail_url=unique_item.thumbnail_url,
                ),
            )
    return AccountStats(
        profile=AccountProfile(
            handle=handle,
            account_id=author.id,
            display_name=author.name,
            followers=author.followers,
            following=author.following,
            is_private=bool(author.protected),
            is_verified=author.is_blue_verified,
            avatar_url=author.profile_picture.replace(
                platforms_constants().small_avatar,
                platforms_constants().big_avatar,
            ),
        ),
        posts=posts,
        complete=False,
        since=None if window.capped else window.since,
        scanned_at=window.now,
    )


class ApifyXSource(SavingSource):
    key = "apify"

    @override
    def scan(self, targets: list[ScanTarget]) -> Answers:
        return self.scan_saving(targets, _Unsaved())

    @override
    def scan_saving(self, targets: list[ScanTarget], landed: AccountRead) -> Answers:
        answers = Answers()
        keys = settings.viral.api_keys
        if not targets or not keys:
            return answers
        landing = _Landing(targets, answers, landed)
        handles = landing.handles()
        with one_apify_batch(len(handles)) as held:
            if held:
                self._through_keys(keys, handles, landing)
        return answers

    def _through_keys(
        self,
        keys: list[str],
        handles: list[str],
        keep: AccountRead,
    ) -> None:
        per_run = settings.accounts.apify_x_usd_per_run
        left = list(handles)
        for funded in by_credit(keys):
            room = int(funded.credit_usd // per_run) - 1
            while left and room > 0:
                handle = left.pop(0)
                room -= 1
                try:
                    found = self._read(funded.client, handle)
                except ApifyCreditError:
                    logger.warning(
                        "apify key %s: out of credit at @%s; next key",
                        funded.client.key_hint,
                        handle,
                        exc_info=True,
                    )
                    left.insert(0, handle)
                    break
                except Exception:
                    logger.warning(
                        "apify x run of @%s failed; it goes on",
                        handle,
                        exc_info=True,
                    )
                    continue
                if found is not None:
                    keep.read(handle, found)
            if not left:
                break

    @staticmethod
    def _read(client: ApifyClient, handle: str) -> AccountStats | None:
        accounts = settings.accounts
        now = time.time()
        since = now - accounts.apify_days * platforms_constants().day_s
        run = client.run(
            accounts.apify_x_actor,
            tweet_input(handle, since),
            accounts.apify_run_timeout_s,
        )
        if run.status not in (RunStatus.SUCCEEDED, RunStatus.TIMED_OUT):
            logger.warning(
                "apify x run %s of @%s %s ($%.4f): %s; it goes on",
                run.id,
                handle,
                run.status,
                run.cost_usd,
                run.status_message or "no reason given",
            )
            return None
        items = client.items(run)
        rows = sum(
            1
            for i in items
            if (i.model_extra or {}).get("type") != apify_constants().mock_tweet
        )
        tweets = []
        for each_t in parsed_items(items, ApifyTweet, "tweet"):
            if (
                each_t.own_post
                and each_t.author
                and each_t.author.user_name.lower() == handle
            ):
                tweets.append(each_t)
        logger.info(
            "apify key %s: @%s %d posts of %d rows, run %s %s, $%.4f",
            client.key_hint,
            handle,
            len(tweets),
            rows,
            run.id,
            run.status,
            run.cost_usd,
        )
        newest = max(tweets, key=lambda tweet: tweet.posted_at, default=None)
        if newest is None or newest.author is None or not newest.author.id:
            return None
        capped = run.status == RunStatus.TIMED_OUT or rows >= accounts.apify_x_max_items
        window = _Window(since=since, now=now, capped=capped)
        return _stats(handle, newest.author, tweets, window)
