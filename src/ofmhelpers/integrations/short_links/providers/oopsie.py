# Copyright (C) 2026 jpkrajewski
import logging
from datetime import UTC, date, datetime, time, timedelta
from http import HTTPStatus
from urllib.parse import quote

from pydantic import BaseModel, ValidationError
lazy import requests

from ofmhelpers.db.short_links.catalog.schema import (
    DayStat,
    HourStat,
    LinkDays,
    LinkHours,
    RemoteLink,
    RemoteListing,
    Usage,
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
lazy from ofmhelpers.db.short_links.catalog.schema import NewLink

logger = logging.getLogger(__name__)


class OopsieProvider(LinkProvider):
    key = "oopsie"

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

    def enable_adult(self, remote_id: str) -> None:
        theme = self._theme(remote_id)
        theme.age_gate = True
        what = f"turn 18+ on for {remote_id}"
        if not self._patched(remote_id, theme, what).age_gate:
            msg = f"Oopsie did not keep the 18+ gate on {remote_id}"
            raise LinkError(msg)

    def set_destination(self, remote_id: str, destination: str) -> None:
        theme = self._theme(remote_id)
        if theme.page_type != OopsiePageType.DIRECT:
            msg = f"Oopsie: {remote_id} is a link page, not a direct link"
            raise LinkError(msg)
        theme.destination_url = destination
        what = f"change the target of {remote_id}"
        if not self._patched(remote_id, theme, what).points_to(destination):
            msg = f"Oopsie did not keep the new target of {remote_id}"
            raise LinkError(msg)

    def delete(self, remote_id: str) -> None:
        response = self._call("DELETE", f"/api/pages/{quote(remote_id, safe='')}")
        if response.status_code != HTTPStatus.NOT_FOUND:
            self._checked(response, f"delete {remote_id}")

    def daily(self, remote_ids: list[str], start: date, end: date) -> list[LinkDays]:
        days = [start + timedelta(d) for d in range((end - start).days + 1)]
        by_label = {d.strftime("%m-%d"): d for d in days}
        return [
            LinkDays(
                remote_id=found.slug,
                days=[
                    DayStat(day=by_label[p.label], views=p.views, clicks=p.clicks)
                    for p in found.points
                    if p.label in by_label and (p.views or p.clicks)
                ],
            )
            for found in self._activity(remote_ids, start, end)
        ]

    def hourly(self, remote_ids: list[str], day: date) -> list[LinkHours]:
        return [
            LinkHours(
                remote_id=found.slug,
                hours=[
                    HourStat(
                        hour=datetime.combine(day, time(int(p.label[:2])), tzinfo=UTC),
                        views=p.views,
                        clicks=p.clicks,
                    )
                    for p in found.points
                    if short_links_constants().oopsie_hour_label.fullmatch(p.label)
                    and (p.views or p.clicks)
                ],
            )
            for found in self._activity(remote_ids, day, day)
        ]

    def _activity(
        self,
        remote_ids: list[str],
        start: date,
        end: date,
    ) -> list[LinkActivity]:
        found: dict[str, list[ActivityPoint]] = {}
        batch = self.info().stats_batch
        for i in range(0, len(remote_ids), batch):
            slugs = remote_ids[i : i + batch]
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
                found[item.slug] = [
                    ActivityPoint(label=label, views=views, clicks=clicks)
                    for label, views, clicks in zip(
                        per.labels,
                        item.views,
                        item.clicks,
                        strict=True,
                    )
                ]
        return [LinkActivity(slug=s, points=p) for s, p in found.items()]

    def usage(self) -> Usage:
        return self._data(
            self._call("GET", "/api/account/usage"),
            "read usage",
            OopsieUsage,
        ).usage()
