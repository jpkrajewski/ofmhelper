# Copyright (C) 2026 jpkrajewski

from abc import ABC, abstractmethod
from collections.abc import Collection, Mapping
from datetime import date, datetime, time, timedelta
from typing import Annotated, Self, override
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

from fastapi import Depends, HTTPException, Query
from pydantic import Field, JsonValue, PrivateAttr, model_validator

from ofmhelpers.config import settings
from ofmhelpers.db.jobs.schema import Created
from ofmhelpers.features.jobs.gallery import GalleryAsk, gallery_jobs, hidden_jobs
from ofmhelpers.monitoring.telemetry import LoggedFields
from ofmhelpers.web.access import Action, allowed
from ofmhelpers.web.time_zones import TIME_ZONES
lazy from ofmhelpers.db.jobs.schema import GalleryJobs
lazy from ofmhelpers.db.users.schema import Viewer
lazy from ofmhelpers.web.dependencies import Viewing, Zone

Day = Annotated[date, Field(ge=date(2000, 1, 1), le=date(2100, 1, 1))]


class GalleryQuery(LoggedFields):
    offset: int = Field(default=0, ge=0)
    hidden: bool = False
    date_from: Day | None = None
    date_to: Day | None = None
    va: int | None = Field(default=None, ge=1)
    not_uploaded: bool = False
    _zone: str = PrivateAttr(default=TIME_ZONES[0].zone)

    @model_validator(mode="before")
    @classmethod
    def _blank_is_unset(cls, data: JsonValue) -> JsonValue:
        if isinstance(data, Mapping):
            mapping = {}
            for k, v in data.items():
                if v != "":
                    mapping[k] = v
            return mapping
        return data

    @model_validator(mode="after")
    def _in_order(self) -> Self:
        if self.date_from and self.date_to and self.date_from > self.date_to:
            self.date_from, self.date_to = self.date_to, self.date_from
        return self

    def in_zone(self, zone: str) -> Self:
        self._zone = zone
        return self

    def newest(self) -> Self:
        newest = self.model_copy()
        newest.offset = 0
        newest.hidden = False
        return newest

    @property
    def created(self) -> Created | None:
        if self.date_from is None and self.date_to is None:
            return None
        return Created(
            since=self._midnight(self.date_from) if self.date_from else None,
            until=self._midnight(self.date_to + timedelta(days=1))
            if self.date_to
            else None,
        )

    def _midnight(self, day: date) -> float:
        return datetime.combine(day, time.min, ZoneInfo(self._zone)).timestamp()

    @property
    def today(self) -> date:
        return datetime.now(ZoneInfo(self._zone)).date()

    @property
    def without_dates(self) -> str:
        changed = self.model_copy()
        changed.date_from = None
        changed.date_to = None
        return changed.filters

    @property
    def everyone(self) -> str:
        changed = self.model_copy()
        changed.va = None
        return changed.filters

    def of_maker(self, maker_id: int) -> str:
        changed = self.model_copy()
        changed.va = maker_id
        return changed.filters

    @property
    def uploaded_switched(self) -> str:
        changed = self.model_copy()
        changed.not_uploaded = not self.not_uploaded
        return changed.filters

    @property
    def filters(self) -> str:
        picked = {
            "date_from": self.date_from.isoformat() if self.date_from else None,
            "date_to": self.date_to.isoformat() if self.date_to else None,
            "va": self.va,
            "not_uploaded": 1 if self.not_uploaded else None,
        }
        mapping = {}
        for k, v in picked.items():
            if v is not None:
                mapping[k] = v
        query = urlencode(mapping)
        return f"?{query}" if query else ""


def gallery_query(
    query: Annotated[GalleryQuery, Query()],
    viewer: Viewing,
    zone: Zone,
) -> GalleryQuery:
    if query.va is not None and query.va not in viewer.user_ids:
        raise HTTPException(status_code=404, detail="No such VA")
    return query.in_zone(zone.zone)


GalleryParams = Annotated[GalleryQuery, Depends(gallery_query)]


class PageSize(ABC):
    @abstractmethod
    def size(self) -> int: ...


class GalleryPageSize(PageSize):
    @override
    def size(self) -> int:
        return settings.web.gallery_limit


class DownloadPageSize(PageSize):
    @override
    def size(self) -> int:
        return settings.web.download_gallery_page


def _hides(viewer: Viewer) -> bool:
    return allowed(viewer.access_role, Action.HIDE)


class Gallery:
    def __init__(
        self,
        tasks: Collection[str],
        page_size: PageSize,
        *,
        by_use: bool = False,
    ) -> None:
        self.tasks = set(tasks)
        self.page_size = page_size
        self.by_use = by_use

    def page(self, viewer: Viewer, query: GalleryQuery | None = None) -> GalleryJobs:
        asked = query or GalleryQuery()
        readers = (
            frozenset({str(asked.va)})
            if asked.va is not None
            else frozenset(viewer.actors)
        )
        return gallery_jobs(
            GalleryAsk(
                tasks=frozenset(self.tasks),
                offset=asked.offset,
                limit=self.page_size.size(),
                readers=readers,
                hidden=asked.hidden if _hides(viewer) else None,
                reader=viewer.user.id,
                by_use=self.by_use,
                created=asked.created,
                not_uploaded=asked.not_uploaded,
            ),
        )

    def hidden_count(self, viewer: Viewer) -> int:
        if not _hides(viewer):
            return 0
        return hidden_jobs(frozenset(self.tasks), frozenset(viewer.actors))
