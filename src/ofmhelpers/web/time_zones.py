# Copyright (C) 2026 jpkrajewski

from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from ofmhelpers.features.vas.models import TimeZone

TIME_ZONES = (
    TimeZone(label="Warsaw", zone="Europe/Warsaw"),
    TimeZone(label="Ambala", zone="Asia/Kolkata"),
    TimeZone(label="Manila", zone="Asia/Manila"),
)


def _is_zone(name: str) -> bool:
    try:
        ZoneInfo(name)
    except ZoneInfoNotFoundError, ValueError, OSError:  # silent: unknown zone
        return False
    return True


def time_zone(chosen: str | None) -> TimeZone:
    listed = next((tz for tz in TIME_ZONES if tz.zone == chosen), None)
    if listed is not None:
        return listed
    if chosen and _is_zone(chosen):
        return TimeZone(label=chosen.rsplit("/", 1)[-1].replace("_", " "), zone=chosen)
    return TIME_ZONES[0]
