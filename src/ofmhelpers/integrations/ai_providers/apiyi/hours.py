# Copyright (C) 2026 jpkrajewski

lazy from datetime import datetime

from ofmhelpers.config import settings
from ofmhelpers.integrations.ai_providers.apiyi.constants import apiyi_constants


def slow_notice(now: datetime) -> str:
    apiyi = settings.apiyi
    start, end = apiyi.slow_from_utc_h, apiyi.slow_until_utc_h
    inside = start <= now.hour < end if start <= end else not end <= now.hour < start
    if not inside:
        return ""
    return (
        f"{apiyi_constants().provider} can be slow right now. "
        f"Fastest from {{{end:02d}:00Z}} to {{{start:02d}:00Z}}, {{zone}} time"
    )
