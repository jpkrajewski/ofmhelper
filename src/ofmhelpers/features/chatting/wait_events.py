# Copyright (C) 2026 jpkrajewski

import hashlib
import logging
import time

from pydantic import BaseModel, ConfigDict

from ofmhelpers.config import settings
from ofmhelpers.db.chats import store as chats
from ofmhelpers.db.chats.schema import ChatPlatform, OpenWait
from ofmhelpers.features.chatting import rechecks
from ofmhelpers.features.chatting.constants import chatting_constants
from ofmhelpers.features.chatting.rechecks import ChatKey
from ofmhelpers.features.chatting.sources import source_for
from ofmhelpers.features.chatting.sync import read_now
from ofmhelpers.features.events import Event, emit, listening
from ofmhelpers.features.notifications import service as notifications
from ofmhelpers.integrations.errors import ChatSourceError

logger = logging.getLogger(__name__)

_Model = tuple[ChatPlatform, str]


def waited(seconds: float) -> str:
    seconds = max(int(seconds), 0)
    unit = chatting_constants()
    if seconds < unit.hour:
        return f"{seconds // unit.minute}m"
    if seconds < unit.day:
        minutes = seconds % unit.hour // unit.minute
        return f"{seconds // unit.hour}h {minutes}m"
    hours = seconds % unit.day // unit.hour
    return f"{seconds // unit.day}d {hours}h"


class _Waiting(BaseModel):
    model_config = ConfigDict(frozen=True)
    by_model: dict[_Model, list[OpenWait]]


def _waiting(now: float) -> _Waiting:
    off = settings.chatting.events_off()
    before = now - settings.chatting.unanswered_after_s
    found: dict[_Model, list[OpenWait]] = {}
    for wait in chats.open_waits(before=before):
        if wait.platform.value not in off:
            found.setdefault((wait.platform, wait.model_username), []).append(wait)
    return _Waiting(by_model=found)


def _fresh(platform: ChatPlatform, usernames: set[str]) -> set[str]:
    source = source_for(platform)
    if source is None or not source.configured():
        return set()
    try:
        return read_now(source, usernames)
    except ChatSourceError:
        logger.warning("%s: not read before telling", platform.value, exc_info=True)
        return set()


def _block(
    platform: ChatPlatform,
    models: dict[_Model, list[OpenWait]],
    now: float,
) -> str:
    lines = [f"{platform.label}:"]
    for (_, username), waits in sorted(models.items()):
        lines += ["", f"Chats unanswered ({len(waits)}): @{username}"]
        longest = sorted(waits, key=lambda wait_item: wait_item.started_at)
        items = []
        for wait in longest[: chatting_constants().max_fans]:
            items.append(
                f"- {wait.fan_name or chatting_constants().no_name} (unanswered "
                f"{waited(now - wait.started_at)})",
            )
        lines += items
        if len(longest) > chatting_constants().max_fans:
            lines.append(f"- and {len(longest) - chatting_constants().max_fans} more")
    return "\n".join(lines)


def _event(waiting: dict[_Model, list[OpenWait]], now: float, key: str) -> Event:
    blocks = []
    for platform in ChatPlatform:
        if any(model[0] == platform for model in waiting):
            mapping = {}
            for m, w in waiting.items():
                if m[0] == platform:
                    mapping[m] = w
            blocks.append(_block(platform, mapping, now))
    return Event(
        name="chatting.unanswered",
        title="Chatting:",
        text="\n\n".join(blocks),
        key=key,
        replaces="chatting.unanswered",
    )


def _untold(
    waiting: dict[_Model, list[OpenWait]],
    chats_due: set[ChatKey],
) -> list[OpenWait]:
    due = []
    for waits in waiting.values():
        for wait in waits:
            if (
                ChatKey(platform=wait.platform.value, channel_id=wait.channel_id)
                in chats_due
            ):
                due.append(wait)
    return rechecks.untold(due)


class _Told(BaseModel):
    model_config = ConfigDict(frozen=True)
    models: int = 0
    unread: frozenset[ChatKey] = frozenset()


class _Fresh(BaseModel):
    model_config = ConfigDict(frozen=True)
    names: dict[ChatPlatform, frozenset[str]]

    def has(self, model: _Model) -> bool:
        platform, username = model
        return username in self.names.get(platform, frozenset())


def _fresh_models(models: list[_Model]) -> _Fresh:
    found: dict[ChatPlatform, frozenset[str]] = {}
    platforms = set()
    for platform, _ in models:
        platforms.add(platform)
    for platform in platforms:
        names = set()
        for each_platform, username in models:
            if each_platform == platform:
                names.add(username)
        found[platform] = frozenset(_fresh(platform, names))
    return _Fresh(names=found)


def _unread(due: list[OpenWait], fresh: _Fresh) -> frozenset[ChatKey]:
    unread_keys: set[ChatKey] = set()
    for wait in due:
        if not fresh.has((wait.platform, wait.model_username)):
            unread_keys.add(
                ChatKey(platform=wait.platform.value, channel_id=wait.channel_id),
            )
    return frozenset(unread_keys)


def _tell(now: float, key: str | None, chats_due: set[ChatKey] | None) -> _Told:
    if not listening():
        return _Told()
    with rechecks.one_teller() as mine:
        if not mine:
            return _Told(unread=frozenset(chats_due or ()))
        waiting = _waiting(now).by_model
        due = _untold(waiting, chats_due) if chats_due is not None else []
        if not waiting or (chats_due is not None and not due):
            return _Told()
        fresh = _fresh_models(list(waiting))
        unread = _unread(due, fresh)
        still = {}
        for model, each_waits in _waiting(now).by_model.items():
            if fresh.has(model):
                still[model] = each_waits
        if chats_due is not None:
            new = _untold(still, chats_due)
            if not new:
                return _Told(unread=unread)
            ids = "\n".join(sorted(wait.id for wait in new)).encode()
            key = f"chatting.unanswered:wait:{hashlib.sha256(ids).hexdigest()[:32]}"
        if not still or key is None:
            return _Told(unread=unread)
        emit(_event(still, now, key))
        items: list[OpenWait] = []
        for still_item in still.values():
            items.extend(still_item)
        rechecks.mark_told(items)
        return _Told(models=len(still), unread=unread)


def emit_waiting(now: float | None = None) -> int:
    now = time.time() if now is None else now
    look = int(now // settings.chatting.wait_events_check_s)
    notifications.changed()
    return _tell(now, f"chatting.unanswered:{look}", chats_due=None).models


def recheck_due(now: float | None = None) -> int:
    now = time.time() if now is None else now
    due = rechecks.take_due(now)
    if not due:
        return 0
    notifications.changed()
    try:
        chats_due: set[ChatKey] = set()
        for recheck in due:
            chats_due.add(recheck.chat)
        told = _tell(now, key=None, chats_due=chats_due)
    except Exception:
        rechecks.again(due, now)
        raise
    items = []
    for due_item in due:
        if due_item.chat in told.unread:
            items.append(due_item)
    rechecks.again(items, now)
    return told.models
