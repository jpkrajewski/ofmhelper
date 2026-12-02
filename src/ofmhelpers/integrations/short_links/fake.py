# Copyright (C) 2026 jpkrajewski

import fcntl
import json
import re
import threading
from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta
from functools import lru_cache
from pathlib import Path
from types import MappingProxyType
from typing import Any, override
from urllib.parse import parse_qs, unquote, urlsplit
lazy from collections.abc import Iterator, Mapping

from pydantic import BaseModel, ConfigDict, Field
lazy import requests

from ofmhelpers.config import settings
from ofmhelpers.integrations.outbound import FakeHandler, FakeReply, FakeRoute
from ofmhelpers.integrations.short_links.constants import short_links_constants
from ofmhelpers.integrations.short_links.providers.bouncy_wire import (
    BouncyCreate,
    BouncyLink,
    BouncyMadeLink,
    BouncyTimestamp,
)
from ofmhelpers.integrations.short_links.providers.oopsie_wire import (
    OopsieCreate,
    OopsiePage,
    OopsiePageTheme,
    OopsieThemed,
)


def _body[M: BaseModel](request: requests.PreparedRequest, shape: type[M]) -> M:
    raw = request.body if isinstance(request.body, (str, bytes)) else b"{}"
    return shape.model_validate(json.loads(raw or b"{}"))


def _query[M: BaseModel](request: requests.PreparedRequest, shape: type[M]) -> M:
    found = parse_qs(urlsplit(request.url or "").query)
    mapping = {}
    for k, v in found.items():
        mapping[k] = v[0]
    return shape.model_validate(mapping)


def _path(request: requests.PreparedRequest) -> str:
    return unquote(urlsplit(request.url or "").path)


def _days(start: str, end: str) -> list[date]:
    first, last = date.fromisoformat(start), date.fromisoformat(end)
    items_2: list[date] = []
    for index in range((last - first).days + 1):
        items_2.append(first + timedelta(index))
    return items_2


class Traffic(BaseModel):
    model_config = ConfigDict(frozen=True)

    views: int = 0
    clicks: int = 0


class OopsieActivityRequest(BaseModel, extra="allow"):
    first: str = Field(alias="from")
    last: str = Field(alias="to")
    scope_value: str = Field(alias="scopeValue")


class BouncyUpdate(BaseModel, extra="allow"):
    destination: str | None = None


class BouncyPage(BaseModel):
    page: int = 1
    limit: int = 50


class BouncyRange(BaseModel):
    first: str = Field(alias="from")
    last: str = Field(alias="to")


class FakeAccount(BaseModel):
    links: dict[str, dict[str, Any]] = Field(default_factory=dict)
    limit: int
    active_limit: int | None = None
    adult: list[str] = Field(default_factory=list)
    traffic: dict[str, list[int]] = Field(default_factory=dict)
    hours: dict[str, list[int]] = Field(default_factory=dict)
    calls: list[str] = Field(default_factory=list)

    def numbers(self, link_id: str, day: date) -> Traffic:
        views, clicks = self.traffic.get(f"{link_id}|{day.isoformat()}", [0, 0])
        return Traffic(views=views, clicks=clicks)

    def hour_numbers(self, link_id: str, day: date, hour: int) -> Traffic:
        set_hours = []
        for hour_item in self.hours:
            if hour_item.startswith(f"{link_id}|{day}T"):
                set_hours.append(hour_item)
        if set_hours:
            views, clicks = self.hours.get(f"{link_id}|{day}T{hour:02}", [0, 0])
            return Traffic(views=views, clicks=clicks)
        return self.numbers(link_id, day) if hour == 0 else Traffic()


class _Fake:
    file_name: str
    default_limit: int
    default_active_limit: int | None = None

    def __init__(self, state_dir: str | None) -> None:
        self._path = Path(state_dir) / self.file_name if state_dir else None
        self._memory = self._fresh()
        self._lock = threading.Lock()

    def _fresh(self) -> FakeAccount:
        return FakeAccount(
            limit=self.default_limit,
            active_limit=self.default_active_limit,
        )

    @contextmanager
    def _state(self) -> Iterator[FakeAccount]:
        with self._lock:
            if self._path is None:
                yield self._memory
                return
            self._path.parent.mkdir(parents=True, exist_ok=True)
            with self._path.open("a+", encoding="utf-8") as fh:
                fcntl.flock(fh, fcntl.LOCK_EX)
                fh.seek(0)
                raw = fh.read()
                state = FakeAccount.model_validate_json(raw) if raw else self._fresh()
                yield state
                fh.seek(0)
                fh.truncate()
                fh.write(state.model_dump_json())

    def set_traffic(self, link_id: str, day: date, views: int, clicks: int) -> None:
        with self._state() as state:
            state.traffic[f"{link_id}|{day.isoformat()}"] = [views, clicks]

    def set_hour_traffic(
        self,
        link_id: str,
        hour: datetime,
        views: int,
        clicks: int,
    ) -> None:
        astimezone = hour.astimezone(UTC)
        with self._state() as state:
            state.hours[f"{link_id}|{astimezone.date()}T{astimezone.hour:02}"] = [
                views,
                clicks,
            ]
            day = f"{link_id}|{astimezone.date()}"
            state.traffic[day] = [
                sum(v[0] for k, v in state.hours.items() if k.startswith(f"{day}T")),
                sum(v[1] for k, v in state.hours.items() if k.startswith(f"{day}T")),
            ]

    def remove(self, link_id: str) -> None:
        with self._state() as state:
            del state.links[link_id]

    def set_limit(self, limit: int) -> None:
        with self._state() as state:
            state.limit = limit

    @property
    def calls(self) -> list[str]:
        with self._state() as state:
            return list(state.calls)


class FakeOopsie(_Fake):
    file_name = "oopsie.json"
    default_limit = 50

    @property
    def pages(self) -> MappingProxyType[str, OopsiePage]:
        with self._state() as state:
            mapping = {}
            for slug, page in state.links.items():
                mapping[slug] = OopsiePage.model_validate(page)
            return MappingProxyType(
                mapping,
            )

    @staticmethod
    def _ok(
        data: Mapping[str, Any] | list[Any],
        status: int = 200,
    ) -> FakeReply:
        return FakeReply.json_body({"success": True, "data": data}, status)

    @staticmethod
    def _no(error: str, status: int) -> FakeReply:
        return FakeReply.json_body({"success": False, "error": error}, status)

    @staticmethod
    def _page(slug: str, theme: OopsiePageTheme) -> OopsiePage:
        now = datetime.now(UTC)
        return OopsiePage(
            slug=slug,
            is_active=True,
            created_at=now,
            updated_at=now,
            links=[],
            theme=theme,
        )

    def add_page(self, slug: str, destination: str, *, age_gate: bool = True) -> None:
        theme = OopsiePageTheme(
            page_type="direct",
            destination_url=destination,
            age_gate=age_gate,
            preferred_public_host="oopsie.bio",
        )
        with self._state() as state:
            state.links[slug] = self._page(slug, theme).model_dump(mode="json")

    def handle(self, request: requests.PreparedRequest) -> FakeReply:  # noqa: PLR0911
        if request.headers.get("x-api-key") != short_links_constants().oopsie_fake_key:
            return self._no("Unauthorized", 401)
        method, path = request.method or "GET", _path(request)
        with self._state() as state:
            state.calls.append(f"{method} {path}")
            if path == "/api/pages" and method == "GET":
                return self._ok(list(state.links.values()))
            if path == "/api/pages" and method == "POST":
                return self._create(state, _body(request, OopsieCreate))
            if path == "/api/account/usage":
                return self._ok(
                    {
                        "pages_used": len(state.links),
                        "effective_limit": state.limit,
                        "is_unlimited": False,
                    },
                )
            if path == "/api/analytics/activity":
                return self._activity(state, _body(request, OopsieActivityRequest))
            if match := re.fullmatch(r"/api/pages/([^/]+)", path):
                return self._one(state, method, match[1], request)
        return self._no("Not found", 404)

    def _create(self, state: FakeAccount, body: OopsieCreate) -> FakeReply:
        slug = body.slug
        if slug in state.links:
            return self._no("Slug already taken", 409)
        if len(state.links) >= state.limit:
            return self._no("Page limit reached for your plan", 402)
        theme = OopsiePageTheme.model_validate(body.theme.model_dump(mode="json"))
        page = self._page(slug, theme).model_dump(mode="json")
        state.links[slug] = page
        return self._ok(page, 201)

    def _one(
        self,
        state: FakeAccount,
        method: str,
        slug: str,
        request: requests.PreparedRequest,
    ) -> FakeReply:
        page = state.links.get(slug)
        if page is None:
            return self._no("Page not found", 404)
        if method == "DELETE":
            del state.links[slug]
            return self._ok({"deleted": True, "clicks_deleted": 0})
        if method == "PATCH":
            page["theme"] = _body(request, OopsieThemed).theme.model_dump(mode="json")
            page["updated_at"] = datetime.now(UTC).isoformat()
        return self._ok(page)

    def _activity(self, state: FakeAccount, body: OopsieActivityRequest) -> FakeReply:
        days = _days(body.first, body.last)
        slugs = []
        for part in body.scope_value.split(","):
            if part in state.links:
                slugs.append(part)
        if len(days) == 1:
            [day] = days
            series = []
            for each_slug in slugs:
                views_list = []
                clicks_list = []
                for each_h in range(24):
                    numbers = state.hour_numbers(each_slug, day, each_h)
                    views_list.append(numbers.views)
                    clicks_list.append(numbers.clicks)
                series.append(
                    {
                        "slug": each_slug,
                        "views": views_list,
                        "clicks": clicks_list,
                    },
                )
            labels = []
            for index in range(24):
                labels.append(f"{index:02}:00")
            interval = "hour"
        else:
            series = []
            for each_slug_2 in slugs:
                views_list_2 = []
                clicks_list_2 = []
                for each_d_2 in days:
                    numbers_2 = state.numbers(each_slug_2, each_d_2)
                    views_list_2.append(numbers_2.views)
                    clicks_list_2.append(numbers_2.clicks)
                series.append(
                    {
                        "slug": each_slug_2,
                        "views": views_list_2,
                        "clicks": clicks_list_2,
                    },
                )
            labels = []
            for each_d in days:
                labels.append(each_d.strftime("%m-%d"))
            interval = "day"
        return self._ok(
            {"perSlug": {"labels": labels, "interval": interval, "series": series}},
        )


class FakeBouncy(_Fake):
    file_name = "bouncy.json"
    default_limit = 10
    default_active_limit = 5

    @property
    def links(self) -> MappingProxyType[str, BouncyLink]:
        with self._state() as state:
            mapping = {}
            for link_id, link in state.links.items():
                mapping[link_id] = BouncyLink.model_validate(link)
            return MappingProxyType(
                mapping,
            )

    @property
    def adult(self) -> set[str]:
        with self._state() as state:
            return set(state.adult)

    @staticmethod
    def _new(
        state: FakeAccount,
        slug: str,
        destination: str,
        domain: str,
    ) -> BouncyLink:
        active = sum(x["isActive"] for x in state.links.values()) < (
            state.active_limit or 0
        )
        link_id = slug if domain == "bouncy.ai" else f"{domain}__{slug}"
        now = datetime.now(UTC)
        stamp = BouncyTimestamp(
            _seconds=int(now.timestamp()),
            _nanoseconds=now.microsecond * 1000,
        )
        link = BouncyLink(
            id=link_id,
            slug=slug,
            domain=domain,
            destination=destination,
            url=f"https://{domain}/{slug}",
            isActive=active,
            createdAt=stamp,
            updatedAt=stamp,
        )
        state.links[link_id] = link.model_dump(by_alias=True)
        return link

    def add_link(self, slug: str, destination: str, domain: str = "bouncy.ai") -> str:
        with self._state() as state:
            return self._new(state, slug, destination, domain).id

    def handle(self, request: requests.PreparedRequest) -> FakeReply:  # noqa: PLR0911
        if (
            request.headers.get("Authorization")
            != f"Bearer {short_links_constants().bouncy_fake_key}"
        ):
            return FakeReply.json_body(
                {"error": "Unauthorized", "message": "Invalid API key"},
                401,
            )
        method, path = request.method or "GET", _path(request).removeprefix("/v1")
        with self._state() as state:
            state.calls.append(f"{method} {path}")
            if path == "/links" and method == "GET":
                return self._list(state, _query(request, BouncyPage))
            if path == "/links" and method == "POST":
                return self._create(state, _body(request, BouncyCreate))
            if path == "/account/limits":
                return self._limits(state)
            if match := re.fullmatch(r"/analytics/links/(.+)", path):
                return self._analytics(state, match[1], _query(request, BouncyRange))
            if match := re.fullmatch(r"/links/(.+)", path):
                return self._link(state, method, match[1], request)
        return FakeReply.json_body({"error": "Not Found"}, 404)

    @staticmethod
    def _limits(state: FakeAccount) -> FakeReply:
        links = {
            "total": len(state.links),
            "totalLimit": state.limit,
            "active": sum(x["isActive"] for x in state.links.values()),
            "activeLimit": -1 if state.active_limit is None else state.active_limit,
        }
        return FakeReply.json_body({"success": True, "data": {"links": links}})

    @staticmethod
    def _list(state: FakeAccount, query: BouncyPage) -> FakeReply:
        page, limit = query.page, query.limit
        items = list(state.links.values())
        return FakeReply.json_body(
            {
                "data": items[(page - 1) * limit : page * limit],
                "pagination": {
                    "page": page,
                    "limit": limit,
                    "totalCount": len(items),
                    "totalPages": -(-len(items) // limit),
                    "hasMore": page * limit < len(items),
                },
            },
        )

    def _create(self, state: FakeAccount, body: BouncyCreate) -> FakeReply:
        domain = body.domain
        slug = body.slug.lower()
        if any(
            x["slug"] == slug and x["domain"] == domain for x in state.links.values()
        ):
            return FakeReply.json_body(
                {"error": "Custom slug or domain already taken"},
                400,
            )
        if len(state.links) >= state.limit:
            return FakeReply.json_body(
                {
                    "error": "You have reached the maximum number of deeplinks",
                    "code": "TOTAL_LINK_LIMIT_REACHED",
                },
                403,
            )
        link = self._new(state, slug, body.url, domain)
        made = BouncyMadeLink(
            id=link.id,
            slug=link.slug,
            domain=link.domain,
            destination=link.destination,
            url=link.url,
            isActive=link.is_active,
            createdAt=datetime.fromtimestamp(link.created_at.seconds, UTC),
        )
        return FakeReply.json_body(
            {"success": True, "data": made.model_dump(by_alias=True, mode="json")},
            201,
        )

    def _link(
        self,
        state: FakeAccount,
        method: str,
        link_id: str,
        request: requests.PreparedRequest,
    ) -> FakeReply:
        if link_id not in state.links:
            return FakeReply.json_body(
                {"error": "Not Found", "message": "Deeplink not found"},
                404,
            )
        if method == "DELETE":
            del state.links[link_id]
            adult_2 = []
            for adult_item in state.adult:
                if adult_item != link_id:
                    adult_2.append(adult_item)
            state.adult = adult_2
            return FakeReply.json_body({"success": True, "id": link_id})
        if method == "PUT":
            update = _body(request, BouncyUpdate)
            if update.destination:
                state.links[link_id]["destination"] = update.destination
            body = update.model_dump(exclude_none=True)
            known = {
                "destination",
                "title",
                "forceAdultWarning",
                "adultContentCheckpoint",
            }
            if body.get("forceAdultWarning") and link_id not in state.adult:
                state.adult.append(link_id)
            return FakeReply.json_body(
                {
                    "success": True,
                    "id": link_id,
                    "updatedFields": sorted(known & set(body)),
                },
            )
        return FakeReply.json_body({"success": True, "data": state.links[link_id]})

    @staticmethod
    def _analytics(state: FakeAccount, link_id: str, query: BouncyRange) -> FakeReply:
        if link_id not in state.links:
            return FakeReply.json_body({"error": "Not Found"}, 404)
        days = _days(query.first, query.last)
        if len(days) == 1:
            [day] = days
            buckets = []
            for index in range(24):
                for each_n in [state.hour_numbers(link_id, day, index)]:
                    if each_n.views or each_n.clicks:
                        buckets.append(
                            {
                                "date": f"{day} {index:02}",
                                "views": each_n.views,
                                "clicks": each_n.clicks,
                            },
                        )
            return FakeReply.json_body({"id": link_id, "dailyViews": buckets})
        daily = []
        for day_item in days:
            for each_n_2 in [state.numbers(link_id, day_item)]:
                if each_n_2.views or each_n_2.clicks:
                    daily.append(
                        {
                            "date": day_item.isoformat(),
                            "views": each_n_2.views,
                            "clicks": each_n_2.clicks,
                        },
                    )
        return FakeReply.json_body({"id": link_id, "dailyViews": daily})


@lru_cache(maxsize=4)
def _fake_oopsie(state_dir: str) -> FakeOopsie:
    return FakeOopsie(state_dir or None)


@lru_cache(maxsize=4)
def _fake_bouncy(state_dir: str) -> FakeBouncy:
    return FakeBouncy(state_dir or None)


def fake_oopsie() -> FakeOopsie:
    return _fake_oopsie(settings.infra.fakes_dir)


def fake_bouncy() -> FakeBouncy:
    return _fake_bouncy(settings.infra.fakes_dir)


class OopsieHandler(FakeHandler):
    @override
    def __call__(
        self,
        request: requests.PreparedRequest,
        _proxies: Mapping[str, str],
    ) -> FakeReply:
        return fake_oopsie().handle(request)


class BouncyHandler(FakeHandler):
    @override
    def __call__(
        self,
        request: requests.PreparedRequest,
        _proxies: Mapping[str, str],
    ) -> FakeReply:
        return fake_bouncy().handle(request)


def routes() -> list[FakeRoute]:
    return [
        FakeRoute(host="oopsie.bio", handler=OopsieHandler()),
        FakeRoute(host="api.bouncy.ai", handler=BouncyHandler()),
    ]
