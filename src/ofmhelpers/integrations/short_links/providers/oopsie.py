# Copyright (C) 2026 jpkrajewski
import logging
from contextlib import contextmanager
from datetime import UTC, date, datetime, time, timedelta
from http import HTTPStatus
from typing import override
from urllib.parse import quote
lazy from collections.abc import Iterator

from pydantic import BaseModel, ValidationError
from redis import RedisError
lazy import requests

from ofmhelpers.cache import get_redis
from ofmhelpers.config import settings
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
    SlugTakenError,
    UngatedError,
)
from ofmhelpers.integrations.short_links.providers.base import LinkProvider, listed
from ofmhelpers.integrations.short_links.providers.constants import (
    OopsiePageType,
    short_links_constants,
)
from ofmhelpers.integrations.short_links.providers.oopsie_wire import (
    ActivityPoint,
    LinkActivity,
    OopsieActivity,
    OopsieAnswer,
    OopsieCreate,
    OopsieCreateTheme,
    OopsieHeaders,
    OopsiePage,
    OopsiePages,
    OopsiePageTheme,
    OopsieSeries,
    OopsieThemed,
    OopsieUsage,
)
lazy from ofmhelpers.db.documents.short_links import Usage
lazy from ofmhelpers.db.short_links.catalog.schema import NewLink

logger = logging.getLogger(__name__)


class OopsieProvider(LinkProvider):
    key = "oopsie"

    @override
    def _headers(self) -> OopsieHeaders:
        return OopsieHeaders(api_key=self.api_key)

    def _checked(self, response: requests.Response, what: str) -> OopsieAnswer:
        if not response.ok:
            raise self._failed(response, what)
        try:
            answer = OopsieAnswer.model_validate_json(response.content)
        except ValidationError as exc:
            raise self._unreadable(response, what, exc) from exc
        if not answer.success:
            raise self._failed(response, what)
        return answer

    def _data[M: BaseModel](
        self,
        response: requests.Response,
        what: str,
        shape: type[M],
    ) -> M:
        answer = self._checked(response, what)
        try:
            return shape.model_validate(answer.data)
        except ValidationError as exc:
            raise self._unreadable(response, what, exc) from exc

    @override
    def create(self, link: NewLink) -> RemoteLink:
        payload = OopsieCreate(
            slug=link.slug,
            display_name=link.title or link.slug,
            theme=OopsieCreateTheme(
                page_type=OopsiePageType.DIRECT,
                age_gate=True,
                preferred_public_host=link.domain,
                destination_url=link.destination,
            ),
        )
        response = self._call(
            "POST",
            "/api/pages",
            json=payload.model_dump(mode="json"),
        )
        if response.status_code == HTTPStatus.CONFLICT:
            msg = f"Oopsie: {link.slug} is taken"
            raise SlugTakenError(msg)
        if response.status_code != HTTPStatus.CREATED:
            raise self._failed(response, f"make {link.slug}")
        made = self._data(response, f"make {link.slug}", OopsiePage).remote()
        if not made.adult:
            try:
                self.delete(made.remote_id)
            except LinkError as exc:
                msg = (
                    f"Oopsie: {link.slug} is live without the 18+ gate and could"
                    " not be deleted: delete it"
                )
                raise UngatedError(msg, made) from exc
            msg = f"Oopsie did not keep the 18+ gate on {link.slug}: link deleted"
            raise LinkError(msg)
        return made

    @override
    def list_links(self) -> RemoteListing:
        pages = self._data(self._call("GET", "/api/pages"), "list pages", OopsiePages)
        return listed(self.key, pages.root, OopsiePage.listed_remote)

    def _theme(self, slug: str) -> OopsiePageTheme:
        return self._data(
            self._call("GET", f"/api/pages/{quote(slug, safe='')}"),
            f"read {slug}",
            OopsiePage,
        ).theme

    def _patched(self, slug: str, theme: OopsiePageTheme, what: str) -> OopsiePageTheme:
        response = self._call(
            "PATCH",
            f"/api/pages/{quote(slug, safe='')}",
            json=OopsieThemed(theme=theme).model_dump(mode="json"),
        )
        return self._data(response, what, OopsieThemed).theme

    @contextmanager
    def _page_lock(self, slug: str) -> Iterator[None]:
        wait_s = settings.links.write_lock_s
        lock = None
        try:
            lock = get_redis().lock(
                f"links:write:{self.key}:{slug}",
                timeout=wait_s,
                blocking_timeout=wait_s,
            )
            held = bool(lock.acquire())
        except RedisError:
            logger.warning(
                "oopsie %s: page lock unavailable, writing without it",
                slug,
                exc_info=True,
            )
            held = False
            lock = None
        if lock is not None and not held:
            msg = f"Oopsie: {slug} is being changed right now: try again"
            raise LinkError(msg)
        try:
            yield
        finally:
            if held and lock is not None:
                try:
                    lock.release()
                except RedisError:
                    logger.warning(
                        "oopsie page lock for %s not released",
                        slug,
                        exc_info=True,
                    )

    @override
    def enable_adult(self, remote_id: str) -> None:
        what = f"turn 18+ on for {remote_id}"
        with self._page_lock(remote_id):
            theme = self._theme(remote_id)
            theme.age_gate = True
            kept = self._patched(remote_id, theme, what)
        if not kept.age_gate:
            msg = f"Oopsie did not keep the 18+ gate on {remote_id}"
            raise LinkError(msg)

    @override
    def set_destination(self, remote_id: str, destination: str) -> None:
        what = f"change the target of {remote_id}"
        with self._page_lock(remote_id):
            theme = self._theme(remote_id)
            if theme.page_type != OopsiePageType.DIRECT:
                msg = f"Oopsie: {remote_id} is a link page, not a direct link"
                raise LinkError(msg)
            theme.destination_url = destination
            theme.age_gate = True
            kept = self._patched(remote_id, theme, what)
        if not kept.points_to(destination) or not kept.age_gate:
            msg = f"Oopsie did not keep the new target of {remote_id} with its 18+ gate"
            raise LinkError(msg)

    @override
    def delete(self, remote_id: str) -> None:
        response = self._call("DELETE", f"/api/pages/{quote(remote_id, safe='')}")
        if response.status_code != HTTPStatus.NOT_FOUND:
            self._checked(response, f"delete {remote_id}")

    @override
    def daily(self, remote_ids: list[str], start: date, end: date) -> list[LinkDays]:
        days = []
        for index in range((end - start).days + 1):
            days.append(start + timedelta(index))
        by_label = {}
        for day in days:
            by_label[day.strftime("%m-%d")] = day
        link_days_list: list[LinkDays] = []
        for found in self._activity(remote_ids, start, end):
            days_2 = []
            for point in found.points:
                if point.label in by_label and (point.views or point.clicks):
                    days_2.append(
                        DayStat(
                            day=by_label[point.label],
                            views=point.views,
                            clicks=point.clicks,
                        ),
                    )
            link_days_list.append(
                LinkDays(
                    remote_id=found.slug,
                    days=days_2,
                ),
            )
        return link_days_list

    @override
    def hourly(self, remote_ids: list[str], day: date) -> list[LinkHours]:
        link_hours_list: list[LinkHours] = []
        for found in self._activity(remote_ids, day, day):
            hours = []
            for point in found.points:
                if short_links_constants().oopsie_hour_label.fullmatch(
                    point.label,
                ) and (point.views or point.clicks):
                    hours.append(
                        HourStat(
                            hour=datetime.combine(
                                day,
                                time(int(point.label[:2])),
                                tzinfo=UTC,
                            ),
                            views=point.views,
                            clicks=point.clicks,
                        ),
                    )
            link_hours_list.append(
                LinkHours(
                    remote_id=found.slug,
                    hours=hours,
                ),
            )
        return link_hours_list

    def _activity(
        self,
        remote_ids: list[str],
        start: date,
        end: date,
    ) -> list[LinkActivity]:
        found: dict[str, list[ActivityPoint]] = {}
        batch = self.info().stats_batch
        for index_item in range(0, len(remote_ids), batch):
            slugs = remote_ids[index_item : index_item + batch]
            data = self._data(
                self._call(
                    "POST",
                    "/api/analytics/activity",
                    json={
                        "range": "custom",
                        "from": start.isoformat(),
                        "to": end.isoformat(),
                        "tz": "UTC",
                        "scope": "pages",
                        "scopeValue": ",".join(slugs),
                        "breakdown": "slug",
                    },
                ),
                "read analytics",
                OopsieActivity,
            )
            per = data.per_slug or data.time_series
            if per is None:
                msg = "Oopsie sent no analytics numbers"
                raise LinkError(msg)
            series = per.series
            if isinstance(series, OopsieSeries):
                if series.slug is None and len(slugs) != 1:
                    msg = "Oopsie sent one unnamed series for several links"
                    raise LinkError(msg)
                if series.slug is None:
                    series.slug = slugs[0]
                series = [series]
            for item in series:
                if item.slug is None:
                    msg = "Oopsie sent analytics without a slug"
                    raise LinkError(msg)
                activity_points = []
                for label, views, clicks in zip(
                    per.labels,
                    item.views,
                    item.clicks,
                    strict=True,
                ):
                    activity_points.append(
                        ActivityPoint(label=label, views=views, clicks=clicks),
                    )
                found[item.slug] = activity_points
        link_activitys: list[LinkActivity] = []
        for s, p in found.items():
            link_activitys.append(LinkActivity(slug=s, points=p))
        return link_activitys

    @override
    def usage(self) -> Usage:
        return self._data(
            self._call("GET", "/api/account/usage"),
            "read usage",
            OopsieUsage,
        ).usage()
