# Copyright (C) 2026 jpkrajewski

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo
lazy from collections.abc import Collection

from ofmhelpers.db.jobs.schema import Spend, SpendPeriod, UserDay
from ofmhelpers.db.jobs.store import days, sessions, spend
from ofmhelpers.db.users import store as users
from ofmhelpers.db.users.schema import Role, User
from ofmhelpers.features.vas.constants import vas_constants
from ofmhelpers.features.vas.hours import day_hours, worded
from ofmhelpers.features.vas.models import (
    Amount,
    Column,
    OwnerSpend,
    Period,
    TimeZone,
    VaDay,
    VaSpend,
    VasView,
)

_CENT = Decimal("0.01")


def periods(now: datetime) -> list[SpendPeriod]:
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    starts = {
        Period.TODAY: today,
        Period.WEEK: today - timedelta(days=vas_constants().week_days - 1),
        Period.MONTH: today.replace(day=1),
    }
    end = (today + timedelta(days=1)).timestamp()
    spend_periods: list[SpendPeriod] = []
    for period, start in starts.items():
        spend_periods.append(
            SpendPeriod(name=period, from_ts=start.timestamp(), to_ts=end),
        )
    return spend_periods


def _vas(reader: int, user_ids: Collection[int], *, everyone: bool) -> list[User]:
    found = []
    for each_user in users.list_users():
        if each_user.role == Role.VA and (everyone or each_user.id in user_ids):
            found.append(each_user)
    return sorted(
        (user for user in found if user.id != reader),
        key=lambda user: user.label.lower(),
    )


def _columns(user_id: int, sums: list[Spend]) -> list[Column]:
    mine = {}
    for sums_item in sums:
        if sums_item.user_id == user_id:
            mine[sums_item.period] = sums_item
    columns: list[Column] = []
    for period in Period:
        columns.append(
            Column(
                period=period,
                amount=Amount.model_validate(mine[period], from_attributes=True)
                if period in mine
                else Amount(),
            ),
        )
    return columns


def _row(va: User, sums: list[Spend]) -> VaSpend:
    return VaSpend(
        user_id=va.id,
        name=va.label,
        active=va.active,
        columns=_columns(va.id, sums),
    )


def _totals(rows: list[VaSpend]) -> list[Column]:
    totals = dict.fromkeys(Period, Amount())
    for row in rows:
        for column in row.columns:
            totals[column.period] = totals[column.period].plus(column.amount)
    columns: list[Column] = []
    for period, amount in totals.items():
        columns.append(Column(period=period, amount=amount))
    return columns


def _owners(vas: list[User], rows: list[VaSpend]) -> list[OwnerSpend]:
    names = {}
    for user in users.list_users():
        names[user.id] = user.label
    grouped: dict[int | None, list[VaSpend]] = {}
    for va, row in zip(vas, rows, strict=True):
        grouped.setdefault(va.owner_id, []).append(row)
    found = []
    for owner_id, rows_of in grouped.items():
        found.append(OwnerSpend(owner=names.get(owner_id or 0), vas=rows_of))
    return sorted(
        found,
        key=lambda found_item: (
            found_item.owner is None,
            (found_item.owner or "").lower(),
        ),
    )


def _clock(at: float, zone: ZoneInfo) -> str:
    return datetime.fromtimestamp(at, zone).strftime("%H:%M")


def _logged_out(day: UserDay, va: User, zone: ZoneInfo, today: date) -> str:
    outs = []
    for logged_out_at in (day.logout_at, day.idle_logout_at):
        if logged_out_at is not None:
            outs.append(logged_out_at)
    out = max(outs, default=None)
    if day.last_login_at is not None and (out is None or day.last_login_at > out):
        if day.day == today and va.last_seen_at is not None:
            return f"Active {_clock(va.last_seen_at, zone)}"
        return vas_constants().none
    if out is None:
        return vas_constants().none
    return _clock(out, zone) + (" · idle" if out == day.idle_logout_at else "")


def _day(day: UserDay, va: User, zone: ZoneInfo, today: date, worked_s: float) -> VaDay:
    first = day.first_login_at
    return VaDay(
        user_id=va.id,
        name=va.label,
        day=day.day,
        logged_in=_clock(first, zone) if first is not None else vas_constants().none,
        logged_out=_logged_out(day, va, zone, today),
        hours=worded(worked_s),
        reels=day.reels,
        spent=f"${day.usd.quantize(_CENT):,}"
        if day.usd is not None
        else vas_constants().none,
    )


def _days(vas: list[User], month: SpendPeriod, at: datetime) -> list[VaDay]:
    zone = at.tzinfo
    if not isinstance(zone, ZoneInfo):
        return []
    by_id = {}
    for index, va in enumerate(vas):
        by_id[va.id] = (index, va)
    found = days(
        list(by_id),
        month.from_ts,
        month.to_ts,
        zone.key,
        vas_constants().reel_tasks,
    )
    spans = sessions(list(by_id), month.from_ts, month.to_ts)
    worked = {}
    for hour in day_hours(spans, vas, zone):
        worked[(hour.user_id, hour.day)] = hour.seconds
    rows = sorted(
        found,
        key=lambda found_item: (
            -found_item.day.toordinal(),
            by_id[found_item.user_id][0],
        ),
    )
    _days_2: list[VaDay] = []
    for row in rows:
        _days_2.append(
            _day(
                row,
                by_id[row.user_id][1],
                zone,
                at.date(),
                worked.get((row.user_id, row.day), 0.0),
            ),
        )
    return _days_2


def page_view(
    reader: int,
    user_ids: Collection[int],
    *,
    everyone: bool,
    zone: TimeZone,
    now: datetime | None = None,
) -> VasView:
    astimezone = (now or datetime.now(UTC)).astimezone(ZoneInfo(zone.zone))
    vas = _vas(reader, user_ids, everyone=everyone)
    spans = periods(astimezone)
    items = []
    for vas_item in vas:
        items.append(vas_item.id)
    sums = spend(items, spans)
    rows = []
    for each_va in vas:
        rows.append(_row(each_va, sums))
    month = next(span for span in spans if span.name == Period.MONTH)
    return VasView(
        owners=_owners(vas, rows),
        totals=_totals(rows),
        days=_days(vas, month, astimezone),
        grouped=everyone,
        zone=zone.label,
    )
