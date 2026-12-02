# Copyright (C) 2026 jpkrajewski

import time
from datetime import datetime
from statistics import mean
from zoneinfo import ZoneInfo

from ofmhelpers.config import settings
from ofmhelpers.db.chats import store as chats
from ofmhelpers.db.chats.schema import ChatPlatform, FanMessage, LateWait, ModelReport
from ofmhelpers.features.chatting.constants import chatting_constants
from ofmhelpers.features.chatting.reached import reached_names
from ofmhelpers.features.chatting.recent import remember


def _duration(seconds: float) -> str:
    total = round(seconds)
    if total < chatting_constants().minute_s:
        return f"{total} s"
    minutes, rest_s = divmod(total, chatting_constants().minute_s)
    if minutes < chatting_constants().hour_min:
        return f"{minutes} min {rest_s} s"
    hours, rest_min = divmod(minutes, chatting_constants().hour_min)
    return f"{hours} h {rest_min} min"


def _when(epoch: float, zone: str) -> str:
    return datetime.fromtimestamp(epoch, ZoneInfo(zone)).strftime("%d %b %H:%M:%S")


def _waits(messages: list[FanMessage]) -> list[FanMessage]:
    mapping = {}
    for message in messages:
        mapping[(message.channel_id, message.replied_at)] = message
    return list(mapping.values())


def _sent_order(wait: FanMessage) -> float:
    if wait.replied_at is None:
        return wait.sent_at
    return -wait.sent_at


def _was_replied(wait: FanMessage) -> bool:
    return wait.replied_at is not None


def _late(wait: FanMessage, now: float, zone: str) -> LateWait:
    return LateWait(
        sent=_when(wait.sent_at, zone),
        replied=_when(wait.replied_at, zone) if wait.replied_at else "No reply yet",
        waited=_duration((wait.replied_at or now) - wait.sent_at),
        fan_name=wait.fan_name,
        text=wait.text,
    )


def model_report(platform: ChatPlatform, username: str, zone: str) -> ModelReport:
    now = time.time()
    limit_s = settings.chatting.unanswered_after_s
    lookback_s = settings.chatting.lookback_s
    waits = _waits(chats.fan_messages(platform, username, now - lookback_s))
    answered = []
    for wait in waits:
        if wait.replied_at is not None:
            answered.append(wait.replied_at - wait.sent_at)
    late = []
    for each_w in waits:
        if (each_w.replied_at or now) - each_w.sent_at > limit_s:
            late.append(each_w)
    late_2 = []
    for late_item in sorted(sorted(late, key=_sent_order), key=_was_replied):
        late_2.append(_late(late_item, now, zone))
    return ModelReport(
        username=username,
        average_response_time=_duration(mean(answered)) if answered else None,
        period_h=lookback_s // chatting_constants().hour_s,
        late_after_min=limit_s // chatting_constants().minute_s,
        late=late_2,
    )


def remember_visit(user_id: int, platform: ChatPlatform, username: str) -> None:
    if username in platform_models(platform):
        remember(user_id, platform, username)


def platform_models(platform: ChatPlatform) -> list[str]:
    connected = set()
    for account in chats.accounts(platform):
        if not account.is_agency:
            connected.add(account.username)
    reached = set(reached_names(platform))
    return sorted(set(chats.models(platform)) | connected | reached)


def accounts_to_reconnect(platform: ChatPlatform) -> list[str]:
    usernames: list[str] = []
    for account in chats.accounts(platform):
        if account.needs_reconnect:
            usernames.append(account.username)
    return usernames
