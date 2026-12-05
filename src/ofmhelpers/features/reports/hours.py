# Copyright (C) 2026 jpkrajewski

import logging
from datetime import UTC, datetime, timedelta

from pydantic import BaseModel, Field

from ofmhelpers.db.documents.report_runs import DayCount
from ofmhelpers.features.links import keys as link_keys
from ofmhelpers.features.reports.constants import reports_constants
from ofmhelpers.integrations.short_links.errors import LinkError
from ofmhelpers.integrations.short_links.providers import get_link_provider
lazy from ofmhelpers.db.short_links.catalog.schema import LinkHours
lazy from ofmhelpers.db.short_links.models import ShortLink

logger = logging.getLogger(__name__)


class LastDay(BaseModel):
    counts: dict[int, DayCount] = Field(default_factory=dict)
    unread: list[str] = Field(default_factory=list)


def _day_count(
    link: ShortLink,
    read: list[list[LinkHours]],
    start: datetime,
) -> DayCount:
    views = 0
    clicks = 0
    for per_link in read:
        for one in per_link:
            if one.remote_id != link.remote_id:
                continue
            for hour in one.hours:
                if hour.hour >= start:
                    views += hour.views
                    clicks += hour.clicks
    return DayCount(views=views, clicks=clicks)


def window_start(now: float) -> datetime:
    current = datetime.fromtimestamp(now, UTC).replace(
        minute=0,
        second=0,
        microsecond=0,
    )
    return current - timedelta(hours=reports_constants().hours - 1)


def last_day(links: list[ShortLink], owner: int, now: float) -> LastDay:
    start = window_start(now)
    days = sorted({start.date(), datetime.fromtimestamp(now, UTC).date()})
    by_provider: dict[str, list[ShortLink]] = {}
    for link in links:
        if link.remote_id:
            by_provider.setdefault(link.provider, []).append(link)
    found = LastDay()
    for key, mine in sorted(by_provider.items()):
        api_key = link_keys.api_key(owner, key)
        if not api_key:
            continue
        provider = get_link_provider(key)(api_key)
        ids = []
        for mine_item in mine:
            if mine_item.remote_id:
                ids.append(mine_item.remote_id)
        try:
            read = []
            for day in days:
                read.append(provider.hourly(ids, day))
        except LinkError:
            logger.warning("%s: the last 24 hours not read", key, exc_info=True)
            found.unread.append(provider.label())
            continue
        for link in mine:
            found.counts[link.id] = _day_count(link, read, start)
    return found
