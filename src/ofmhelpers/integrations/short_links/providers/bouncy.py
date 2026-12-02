# Copyright (C) 2026 jpkrajewski

import logging
from datetime import date, timedelta
from http import HTTPStatus
from typing import override
from urllib.parse import quote

from pydantic import BaseModel, ConfigDict, ValidationError
lazy import requests

from ofmhelpers.db.short_links.catalog.schema import (
    DayStat,
    HourStat,
    LinkDays,
    LinkHours,
    RemoteLink,
    RemoteListing,
)
from ofmhelpers.integrations.short_links.errors import (
    LinkError,
    QuotaError,
    SlugTakenError,
    UngatedError,
)
from ofmhelpers.integrations.short_links.providers.base import (
    LinkProvider,
    listed,
)
from ofmhelpers.integrations.short_links.providers.bouncy_wire import (
    BouncyAdultUpdate,
    BouncyAnalytics,
    BouncyCreate,
    BouncyCreated,
    BouncyDestinationUpdate,
    BouncyHeaders,
    BouncyLimits,
    BouncyLink,
    BouncyLinks,
    BouncyMade,
    BouncyUpdated,
    Bucket,
)
from ofmhelpers.integrations.short_links.providers.constants import (
    BouncyField,
    short_links_constants,
)
lazy from ofmhelpers.db.documents.short_links import Usage
lazy from ofmhelpers.db.short_links.catalog.schema import NewLink

logger = logging.getLogger(__name__)


class Span(BaseModel):
    model_config = ConfigDict(frozen=True)

    first: date
    last: date


def _spans(start: date, end: date, size: int) -> list[Span]:
    spans: list[Span] = []
    while start <= end:
        last = min(start + timedelta(days=size - 1), end)
        spans.append(Span(first=start, last=last))
        start = last + timedelta(days=1)
    return spans


class BouncyProvider(LinkProvider):
    key = "bouncy"

    @override
    def _headers(self) -> BouncyHeaders:
        return BouncyHeaders(authorization=f"Bearer {self.api_key}")

    @staticmethod
    def _path(remote_id: str) -> str:
        return f"/links/{quote(remote_id, safe='')}"

    def _answer[M: BaseModel](
        self,
        response: requests.Response,
        shape: type[M],
        what: str,
    ) -> M:
        if not response.ok:
            raise self._failed(response, what)
        try:
            return shape.model_validate_json(response.content)
        except ValidationError as exc:
            raise self._unreadable(response, what, exc) from exc

    def _refused(self, response: requests.Response, link: NewLink) -> LinkError:
        message = self._error(response)
        if "taken" in message.lower():
            return SlugTakenError(f"Bouncy: {link.domain}/{link.slug} is taken")
        problem = self._problem(response)
        if (
            response.status_code == HTTPStatus.FORBIDDEN
            and problem is not None
            and problem.error_code in short_links_constants().bouncy_quota_codes
        ):
            return QuotaError(f"Bouncy plan limit reached: {message}")
        return self._failed(response, f"make {link.domain}/{link.slug}")

    @override
    def create(self, link: NewLink) -> RemoteLink:
        payload = BouncyCreate(
            url=link.destination,
            slug=link.slug,
            domain=link.domain,
            behavior=self.info().behavior or None,
        )
        response = self._call(
            "POST",
            "/links",
            json=payload.model_dump(exclude_none=True),
        )
        if not response.ok:
            raise self._refused(response, link)
        what = f"make {link.domain}/{link.slug}"
        made_id = self._answer(response, BouncyMade, what).data.id
        try:
            self.enable_adult(made_id)
        except LinkError:
            logger.warning(
                "bouncy %s: no 18+ gate, deleting it",
                made_id,
                exc_info=True,
            )
            try:
                self.delete(made_id)
            except LinkError as exc:
                raise self._ungated(response, what, made_id) from exc
            raise
        return self._answer(response, BouncyCreated, what).data.remote(adult=True)

    def _ungated(
        self,
        response: requests.Response,
        what: str,
        made_id: str,
    ) -> LinkError:
        msg = (
            f"Bouncy: {made_id} is live without the 18+ gate and could"
            " not be deleted: delete it"
        )
        try:
            made = self._answer(response, BouncyCreated, what).data
        except LinkError:  # silent: _unreadable logged the answer with its trace
            return LinkError(msg)
        return UngatedError(msg, made.remote(adult=False))

    @override
    def list_links(self) -> RemoteListing:
        found = RemoteListing()
        page = 1
        while True:
            response = self._call(
                "GET",
                "/links",
                params={
                    "page": page,
                    "limit": short_links_constants().bouncy_page_size,
                    "type": "deeplink",
                },
            )
            answer = self._answer(response, BouncyLinks, "list links")
            found.add(listed(self.key, answer.data, BouncyLink.listed_remote))
            if not answer.pagination.has_more:
                return found
            page += 1

    def _updated(self, response: requests.Response, what: str) -> set[str]:
        return set(self._answer(response, BouncyUpdated, what).updated_fields)

    @override
    def enable_adult(self, remote_id: str) -> None:
        what = f"turn 18+ on for {remote_id}"
        response = self._call(
            "PUT",
            self._path(remote_id),
            json=BouncyAdultUpdate().model_dump(by_alias=True),
        )
        if BouncyField.FORCE_ADULT_WARNING not in self._updated(response, what):
            msg = f"Bouncy did not take the 18+ gate on {remote_id}"
            raise LinkError(msg)

    @override
    def set_destination(self, remote_id: str, destination: str) -> None:
        what = f"change the target of {remote_id}"
        response = self._call(
            "PUT",
            self._path(remote_id),
            json=BouncyDestinationUpdate(destination=destination).model_dump(
                by_alias=True,
            ),
        )
        needed = {BouncyField.DESTINATION, BouncyField.FORCE_ADULT_WARNING}
        if not needed <= self._updated(response, what):
            msg = f"Bouncy did not take the new target of {remote_id} with its 18+ gate"
            raise LinkError(msg)

    @override
    def delete(self, remote_id: str) -> None:
        response = self._call("DELETE", self._path(remote_id))
        if not response.ok and response.status_code != HTTPStatus.NOT_FOUND:
            raise self._failed(response, f"delete {remote_id}")

    @override
    def daily(self, remote_ids: list[str], start: date, end: date) -> list[LinkDays]:
        found: list[LinkDays] = []
        for remote_id in dict.fromkeys(remote_ids):
            days = self._days(remote_id, start, end)
            if days is not None:
                found.append(LinkDays(remote_id=remote_id, days=days))
        return found

    @override
    def hourly(self, remote_ids: list[str], day: date) -> list[LinkHours]:
        found: list[LinkHours] = []
        for remote_id in dict.fromkeys(remote_ids):
            buckets = self._buckets(remote_id, day, day)
            if buckets is not None:
                hours = []
                for bucket in buckets:
                    if bucket.views or bucket.clicks:
                        hours.append(
                            HourStat(
                                hour=bucket.hour(),
                                views=bucket.views,
                                clicks=bucket.clicks,
                            ),
                        )
                found.append(LinkHours(remote_id=remote_id, hours=hours))
        return found

    def _days(self, remote_id: str, start: date, end: date) -> list[DayStat] | None:
        per_day: dict[date, list[int]] = {}
        for span in _spans(start, end, self.info().max_span_days):
            buckets = self._buckets(remote_id, span.first, span.last)
            if buckets is None:
                return None
            for bucket in buckets:
                day = bucket.hour().date()
                totals = per_day.setdefault(day, [0, 0])
                totals[0] += bucket.views
                totals[1] += bucket.clicks
        day_stats: list[DayStat] = []
        for each_day, (views, clicks) in sorted(per_day.items()):
            day_stats.append(DayStat(day=each_day, views=views, clicks=clicks))
        return day_stats

    def _buckets(self, remote_id: str, first: date, last: date) -> list[Bucket] | None:
        response = self._call(
            "GET",
            f"/analytics/links/{quote(remote_id, safe='')}",
            params={"from": first.isoformat(), "to": last.isoformat()},
        )
        if response.status_code == HTTPStatus.NOT_FOUND:
            logger.warning("bouncy link %s is gone: its numbers are skipped", remote_id)
            return None
        what = f"read analytics of {remote_id}"
        return self._answer(response, BouncyAnalytics, what).daily_views

    @override
    def usage(self) -> Usage:
        response = self._call("GET", "/account/limits")
        return self._answer(response, BouncyLimits, "read limits").data.links.usage()
