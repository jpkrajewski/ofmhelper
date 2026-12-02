# Copyright (C) 2026 jpkrajewski

import json
import threading
import time
import uuid
from datetime import UTC, datetime
from functools import lru_cache
from typing import Any, override
from urllib.parse import urlsplit
lazy from collections.abc import Iterable, Mapping

from pydantic import BaseModel, ConfigDict, Field
lazy import requests
lazy from _typeshed import SupportsRead

from ofmhelpers.integrations.apify.constants import apify_constants
from ofmhelpers.integrations.instagram.fake import CDN, fake_instagram
from ofmhelpers.integrations.outbound import FakeHandler, FakeReply, FakeRoute
from ofmhelpers.integrations.x import fake as x_fake
from ofmhelpers.integrations.x.constants import x_constants


class _RunInput(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="ignore")

    sent_from: str = Field(default="", alias="from")
    since_time: float | None = None
    usernames: list[str] = Field(default_factory=list)
    username: list[str] = Field(default_factory=list)
    newer_than: str | None = Field(default=None, alias="onlyPostsNewerThan")
    results_limit: int = Field(default=10, alias="resultsLimit")


class _Stored(BaseModel):
    model_config = ConfigDict(populate_by_name=True)


class FakeItemError(_Stored):
    url: str
    request_error_messages: list[str] | None = Field(
        default=None,
        serialization_alias="requestErrorMessages",
    )
    error: str
    error_description: str = Field(serialization_alias="errorDescription")


class FakeProfileItem(_Stored):
    input_url: str = Field(serialization_alias="inputUrl")
    id: str
    username: str
    full_name: str = Field(serialization_alias="fullName")
    followers: int = Field(serialization_alias="followersCount")
    following: int = Field(serialization_alias="followsCount")
    private: bool
    verified: bool
    avatar_url: str = Field(serialization_alias="profilePicUrl")
    avatar_url_hd: str = Field(serialization_alias="profilePicUrlHD")


class FakeReelItem(_Stored):
    id: str
    type: str = "Video"
    product_type: str = Field(default="clips", serialization_alias="productType")
    code: str = Field(serialization_alias="shortCode")
    url: str
    video_url: str = Field(serialization_alias="videoUrl")
    thumbnail_url: str = Field(serialization_alias="displayUrl")
    play_count: int = Field(serialization_alias="videoPlayCount")
    view_count: int = Field(serialization_alias="videoViewCount")
    likes: int = Field(serialization_alias="likesCount")
    comments: int = Field(serialization_alias="commentsCount")
    seconds: float = Field(serialization_alias="videoDuration")
    timestamp: str
    owner: str = Field(serialization_alias="ownerUsername")


class FakeTweetAuthor(_Stored):
    user_name: str = Field(serialization_alias="userName")
    id: str
    name: str
    followers: int
    following: int
    profile_picture: str = Field(serialization_alias="profilePicture")


class FakeTweetItem(_Stored):
    type: str = "tweet"
    id: str
    url: str
    created_at: str = Field(serialization_alias="createdAt")
    view_count: int = Field(serialization_alias="viewCount")
    author: FakeTweetAuthor


class FakeMockItem(_Stored):
    type: str = "mock_tweet"
    id: int = -1
    text: str = "From KaitoEasyAPI, a reminder: a minimum charge per call"


def tweet_items(handle: str, since: float) -> list[FakeTweetItem | FakeMockItem]:
    profile = next((p for p in x_fake.PROFILES if p.username == handle.lower()), None)
    found: list[FakeTweetItem | FakeMockItem] = []
    if profile is not None:
        author = FakeTweetAuthor(
            user_name=profile.username,
            id=profile.user_id,
            name=profile.name,
            followers=profile.followers,
            following=12,
            profile_picture=f"{x_fake.CDN}/avatar_normal.jpg",
        )
        for post in profile.posts:
            posted = time.time() - post.age_h * 3600
            if posted < since:
                continue
            post_id = str(
                (int(posted * 1000) - x_constants().snowflake_epoch_ms)
                << apify_constants().snowflake_time_shift,
            )
            found.append(
                FakeTweetItem(
                    id=post_id,
                    url=f"https://x.com/{profile.username}/status/{post_id}",
                    created_at=datetime.fromtimestamp(posted, UTC).strftime(
                        "%a %b %d %H:%M:%S +0000 %Y",
                    ),
                    view_count=post.views,
                    author=author,
                ),
            )
    fake_mock_items = []
    for _ in range(max(apify_constants().x_min_rows - len(found), 0)):
        fake_mock_items.append(FakeMockItem())
    return found + fake_mock_items


def _not_found(username: str) -> FakeItemError:
    return FakeItemError(
        url=f"https://www.instagram.com/{username}",
        error="not_found",
        error_description="Profile does not exist",
    )


class FakeApify:
    def __init__(self) -> None:
        self.runs: dict[str, dict[str, Any]] = {}
        self.datasets: dict[str, list[dict[str, Any]]] = {}
        self.calls: list[tuple[str, str]] = []
        self.inputs: list[dict[str, Any]] = []
        self.credit_left: dict[str, float] = {}
        self.cut_short: set[str] = set()
        self._lock = threading.Lock()

    @staticmethod
    def profile_items(username: str) -> list[FakeProfileItem | FakeItemError]:
        profile = fake_instagram().profiles.get(username)
        if profile is None:
            return [_not_found(username)]
        return [
            FakeProfileItem(
                input_url=f"https://www.instagram.com/{username}",
                id=profile.pk,
                username=profile.username,
                full_name=profile.full_name,
                followers=profile.followers,
                following=profile.following,
                private=profile.is_private,
                verified=profile.is_verified,
                avatar_url=f"{CDN}/avatar-{profile.username}.jpg",
                avatar_url_hd=f"{CDN}/avatar-{profile.username}.jpg",
            ),
        ]

    @staticmethod
    def reel_items(
        username: str,
        limit: int,
        newer_than_s: float | None = None,
    ) -> list[FakeReelItem | FakeItemError]:
        profile = fake_instagram().profiles.get(username)
        if profile is None:
            return [_not_found(username)]
        if profile.is_private:
            return [
                FakeItemError(
                    url=f"https://www.instagram.com/{username}",
                    request_error_messages=[],
                    error="no_items",
                    error_description="Empty or private data for provided input",
                ),
            ]
        rows_2 = []
        for each_row in fake_instagram().rows(profile):
            if newer_than_s is None or each_row.taken_at >= newer_than_s:
                rows_2.append(each_row)
        rows = rows_2[:limit]
        fake_reel_items: list[FakeReelItem | FakeItemError] = []
        for each_row_2 in rows:
            fake_reel_items.append(
                FakeReelItem(
                    id=each_row_2.pk,
                    code=each_row_2.code,
                    url=f"https://www.instagram.com/reel/{each_row_2.code}/",
                    video_url=each_row_2.video,
                    thumbnail_url=each_row_2.thumb,
                    play_count=each_row_2.reel.views,
                    view_count=each_row_2.reel.views // 2,
                    likes=each_row_2.reel.views // 20,
                    comments=each_row_2.reel.views // 500,
                    seconds=each_row_2.reel.duration_s,
                    timestamp=datetime.fromtimestamp(
                        each_row_2.taken_at,
                        UTC,
                    ).isoformat(),
                    owner=username,
                ),
            )
        return fake_reel_items

    def handle(self, request: requests.PreparedRequest) -> FakeReply:  # noqa: PLR0911
        url = urlsplit(request.url or "")
        path = url.path
        with self._lock:
            self.calls.append((request.method or "", path))
        token = str(request.headers.get("Authorization") or "").removeprefix("Bearer ")
        if token == apify_constants().wrong_key:
            return _error(401, "user-or-token-not-found", "User was not found")
        if request.method == "GET" and path == "/v2/users/me/limits":
            left = (
                0.0
                if token == apify_constants().broke_key
                else self.credit_left.get(token, apify_constants().credit_usd)
            )
            used = apify_constants().credit_usd - left
            return FakeReply.json_body(
                {
                    "data": {
                        "limits": {"maxMonthlyUsageUsd": apify_constants().credit_usd},
                        "current": {"monthlyUsageUsd": used},
                    },
                },
            )
        if request.method == "POST" and path.startswith("/v2/acts/"):
            return self._start(path.split("/")[3], token, request.body)
        if request.method == "GET" and path.startswith("/v2/actor-runs/"):
            return self._poll(path.split("/")[3])
        if request.method == "GET" and path.startswith("/v2/datasets/"):
            items = self.datasets.get(path.split("/")[3])
            if items is None:
                return _error(404, "record-not-found", "Dataset was not found")
            return FakeReply.json_body(items)
        return _error(404, "page-not-found", f"No fake for {request.method} {path}")

    def _stored_for(self, actor: str, run_input: _RunInput) -> list[_Stored]:
        if actor == apify_constants().x_scraper:
            return list(tweet_items(run_input.sent_from, run_input.since_time or 0))
        stored: list[_Stored] = []
        if actor == apify_constants().profile_scraper:
            for username in run_input.usernames:
                stored.extend(self.profile_items(username))
            return stored
        newer = _newer_than(run_input.newer_than)
        for username in run_input.username:
            stored.extend(self.reel_items(username, run_input.results_limit, newer))
        return stored

    def _start(
        self,
        actor: str,
        token: str,
        body: bytes | str | Iterable[bytes | str] | SupportsRead[bytes | str] | None,
    ) -> FakeReply:
        if actor not in (
            apify_constants().reel_scraper,
            apify_constants().profile_scraper,
            apify_constants().x_scraper,
        ):
            return _error(404, "record-not-found", f"Actor {actor} was not found")
        if token == apify_constants().broke_key:
            return _error(
                402,
                "not-enough-usage-to-run-paid-actor",
                "You have reached your monthly usage limit",
            )
        sent = body if isinstance(body, bytes | str) else b""
        run_input = json.loads(sent or b"{}")
        with self._lock:
            self.inputs.append({"actor": actor, **run_input})
        stored = self._stored_for(actor, _RunInput.model_validate(run_input))
        items = []
        for stored_item in stored:
            items.append(stored_item.model_dump(by_alias=True, exclude_none=True))
        cut = actor in self.cut_short
        if cut:
            items = items[: len(items) // 2]
        run_id = uuid.uuid4().hex[:17]
        dataset_id = uuid.uuid4().hex[:17]
        reels = []
        for each_i in items:
            if "error" not in each_i:
                reels.append(each_i)
        run = {
            "id": run_id,
            "status": "RUNNING",
            "_final": "ABORTED" if cut else "SUCCEEDED",
            "defaultDatasetId": dataset_id,
            "usageTotalUsd": apify_constants().start_usd,
            "chargedEventCounts": {"reel": max(len(reels) - 1, 0), "actor-start": 1},
            "pricingInfo": {
                "pricingModel": "PAY_PER_EVENT",
                "pricingPerEvent": {
                    "actorChargeEvents": {
                        "reel": {"eventPriceUsd": apify_constants().usd_per_reel},
                        "actor-start": {"eventPriceUsd": apify_constants().start_usd},
                    },
                },
            },
        }
        with self._lock:
            self.runs[run_id] = run
            self.datasets[dataset_id] = items
        shown = {}
        for k, v in run.items():
            if k != "_final":
                shown[k] = v
        return FakeReply.json_body({"data": shown}, status=201)

    def _poll(self, run_id: str) -> FakeReply:
        with self._lock:
            run = self.runs.get(run_id)
            if run is None:
                return _error(404, "record-not-found", "Actor run was not found")
            run["status"] = run["_final"]
            mapping = {}
            for k, v in run.items():
                if k != "_final":
                    mapping[k] = v
            return FakeReply.json_body(
                {"data": mapping},
            )


def _newer_than(value: str | None) -> float | None:
    if not value:
        return None
    days = int(value.split()[0])
    return time.time() - days * 86400


def _error(status: int, kind: str, message: str) -> FakeReply:
    return FakeReply.json_body({"error": {"type": kind, "message": message}}, status)


@lru_cache(maxsize=1)
def fake_apify() -> FakeApify:
    return FakeApify()


class ApifyHandler(FakeHandler):
    @override
    def __call__(
        self,
        request: requests.PreparedRequest,
        _proxies: Mapping[str, str],
    ) -> FakeReply:
        return fake_apify().handle(request)


def routes() -> list[FakeRoute]:
    return [FakeRoute(host=apify_constants().host, handler=ApifyHandler())]
