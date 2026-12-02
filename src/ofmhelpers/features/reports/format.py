# Copyright (C) 2026 jpkrajewski

from datetime import datetime, timedelta

from ofmhelpers.features.reports.constants import reports_constants

_DAY_SLACK = timedelta(hours=1)


def _trim(text: str) -> str:
    return text.removesuffix(".0")


def compact(n: int | None) -> str:
    if n is None:
        return reports_constants().none
    if n < reports_constants().thousand:
        return str(n)
    if n < reports_constants().million:
        return _trim(f"{n / reports_constants().thousand:.1f}") + "k"
    return _trim(f"{n / reports_constants().million:.1f}") + "M"


def money(cents: int | None) -> str:
    if cents is None:
        return reports_constants().none
    if cents >= reports_constants().whole_from_cents:
        return f"${cents / reports_constants().dollar:,.0f}"
    return "$" + f"{cents / reports_constants().dollar:,.2f}".removesuffix(".00")


def percent(value: float | None) -> str:
    if value is None:
        return reports_constants().none
    if value >= reports_constants().precise_below:
        return f"{value:.0f}%"
    return _trim(f"{value:.1f}") + "%"


def window_title(since: datetime, until: datetime) -> str:
    if abs((until - since) - timedelta(days=1)) <= _DAY_SLACK:
        return "Last 24H"
    return f"Since {since.day} {since:%b %H:%M}"
