# Copyright (C) 2026 jpkrajewski

import asyncio
import logging
import time
from datetime import UTC, datetime
from functools import lru_cache
lazy from collections.abc import AsyncIterator, Callable

from pydantic import BaseModel
from redis.exceptions import RedisError

from ofmhelpers.cache.redis import get_redis, subscriber
from ofmhelpers.config import settings
from ofmhelpers.db.chats import store as chats
from ofmhelpers.db.chats.schema import ChatPlatform, DeliveryKind, StoredNotification
from ofmhelpers.db.documents.jobs import JobStatus
from ofmhelpers.db.drive_folders import store as drive_folders
from ofmhelpers.db.jobs.store import list_jobs_page
from ofmhelpers.db.video_jobs import store as video_jobs
from ofmhelpers.features.clone_long.constants import CloneLongTask, clone_long_constants
from ofmhelpers.features.clone_long.domain.enums import JobState, PieceState
from ofmhelpers.features.notifications.constants import notifications_constants
from ofmhelpers.features.notifications.schema import (
    Notification,
    NotificationKind,
    Notifications,
    Reader,
)
lazy from ofmhelpers.db.chats.schema import OpenWait
lazy from ofmhelpers.db.drive_folders.models import DriveTarget
lazy from ofmhelpers.db.jobs.schema import Job
lazy from ofmhelpers.db.video_jobs.schema import StoredVideoJob
lazy from ofmhelpers.features.trials.constants import TrialsPhase, trials_constants
lazy from ofmhelpers.features.trials.schema import Made

logger = logging.getLogger(__name__)

_CHANNEL = "notifications"
_WORDS = {
    DeliveryKind.MASS: "Mass message sent",
    DeliveryKind.SUBSCRIBED: "New subscriber",
}
_THREADS, _TRIALS = "threads", "trials"


def _moment(timestamp: float) -> datetime:
    return datetime.fromtimestamp(timestamp, UTC)


def money(cents: int | None, currency: str | None) -> str:
    amount = (cents or 0) / notifications_constants().cents
    text = f"{amount:.0f}" if amount.is_integer() else f"{amount:.2f}"
    return f"${text}" if currency in (None, "USD") else f"{currency} {text}"


def _event_text(row: StoredNotification) -> str:
    if row.kind == DeliveryKind.SALE:
        return f"Sold {money(row.amount_cents, row.currency)} {row.detail}".strip()
    return _WORDS[row.kind]


def _reconnects(now: float) -> list[Notification]:
    found = []
    for platform in ChatPlatform:
        for account in chats.accounts(platform):
            if account.needs_reconnect:
                item_id = f"reconnect:{platform.value}:{account.account_id}"
                found.append(
                    Notification(
                        id=item_id,
                        event_ids=[item_id],
                        kind=NotificationKind.WARN,
                        title=f"@{account.username}",
                        text=f"Connect {platform.label} again",
                        url=f"/chatting/{platform.value}",
                        at=_moment(now),
                    ),
                )
    return found


def _waits(now: float) -> list[Notification]:
    late = settings.chatting.unanswered_after_s
    per_model: dict[tuple[ChatPlatform, str], list[OpenWait]] = {}
    for wait in sorted(chats.open_waits(before=now - late), key=lambda w: w.started_at):
        per_model.setdefault((wait.platform, wait.model_username), []).append(wait)
    notifications: list[Notification] = []
    for (platform, username), waits in per_model.items():
        event_ids = []
        for each_wait in waits:
            event_ids.append(each_wait.id)
        notifications.append(
            Notification(
                id=f"waits:{platform.value}:{username}",
                event_ids=event_ids,
                kind=NotificationKind.WARN,
                title=f"@{username}",
                text=f"Chats unanswered ({len(waits)})",
                url=platform.model_page(username),
                at=_moment(waits[-1].started_at + late),
            ),
        )
    return notifications


def _chat_events(now: float) -> list[Notification]:
    found = []
    for row in chats.notifications(since=now - settings.chatting.notification_shown_s):
        event_id = f"{row.platform.value}:{row.event_id}"
        found.append(
            Notification(
                id=event_id,
                event_ids=[event_id],
                title=f"@{row.model_username}",
                text=_event_text(row),
                url=row.platform.model_page(row.model_username),
                at=_moment(row.at),
            ),
        )
    return found


class _ThreadsSet(BaseModel):
    login_id: int
    reel_name: str


class _TrialsRun(BaseModel):
    label: str
    login: int


def _made(made: Made) -> str:
    if not made.generated and not made.failed:
        return trials_constants().nothing_new
    text = f"{made.generated} made"
    return f"{text}, {made.failed} failed" if made.failed else text


def _job(job: Job, accounts: list[DriveTarget]) -> Notification | None:
    done = job.status is JobStatus.DONE
    if job.task == _THREADS:
        threads = _ThreadsSet.model_validate(job.params)
        login_id, page = threads.login_id, _THREADS
        text = f"Threads pictures {'ready' if done else 'failed'}: {threads.reel_name}"
    else:
        run = _TrialsRun.model_validate(job.params)
        if run.label not in (TrialsPhase.GENERATE, TrialsPhase.REMAKE):
            return None
        login_id, page = run.login, _TRIALS
        made = _made(Made.model_validate(job.result)) if done else ""
        text = f"Trials ready: {made}" if done else "Trials failed"
    item_id = f"job:{job.id}:{job.status.value}"
    handle = next((a.handle for a in accounts if a.login_id == login_id), None)
    return Notification(
        id=item_id,
        event_ids=[item_id],
        kind=NotificationKind.INFO if done else NotificationKind.WARN,
        title=f"@{handle}" if handle else page.title(),
        text=text,
        url=f"/{page}/{login_id}",
        at=_moment(job.finished_at or job.created_at),
    )


def _first_unfinished(workflow: StoredVideoJob) -> int:
    for piece in workflow.pieces:
        if piece.state != PieceState.SUCCEEDED:
            return piece.index
    return len(workflow.pieces)


def _tries(workflow: StoredVideoJob) -> int:
    total = 0
    for piece in workflow.pieces:
        total += piece.attempts
    return total


def _long_clone_text(job: Job, workflow: StoredVideoJob) -> str | None:
    texts = clone_long_constants()
    count = len(workflow.pieces)
    if job.status is JobStatus.FAILED and count:
        how = (
            texts.refused_word
            if workflow.state == JobState.REFUSED
            else texts.failed_word
        )
        unfinished = _first_unfinished(workflow)
        if unfinished == count:
            return texts.notice_not_joined.format(count=count, how=how)
        return texts.notice_stopped.format(number=unfinished + 1, count=count, how=how)
    if workflow.state == JobState.AWAITING_CONTINUE:
        return texts.notice_ready.format(number=workflow.assembled_pieces, count=count)
    if workflow.state == JobState.SUCCEEDED:
        return texts.notice_done
    return None


def _long_clone(job: Job, workflow: StoredVideoJob) -> Notification | None:
    text = _long_clone_text(job, workflow)
    if text is None:
        return None
    item_id = (
        f"job:{job.id}:{workflow.state}:{workflow.assembled_pieces}:{_tries(workflow)}"
    )
    return Notification(
        id=item_id,
        event_ids=[item_id],
        kind=(
            NotificationKind.WARN
            if job.status is JobStatus.FAILED
            else NotificationKind.INFO
        ),
        title=clone_long_constants().label,
        text=text,
        url=clone_long_constants().prefix,
        at=_moment(job.finished_at or job.created_at),
    )


def _long_clones(jobs: list[Job]) -> list[Notification]:
    ended: dict[str, Job] = {}
    for job in jobs:
        if job.task == CloneLongTask.RUN:
            ended[job.id] = job
    found: list[Notification] = []
    for workflow in video_jobs.for_jobs(list(ended)):
        notice = _long_clone(ended[workflow.job_id], workflow)
        if notice is not None:
            found.append(notice)
    return found


def _jobs(user_id: int, now: float) -> list[Notification]:
    since = now - settings.chatting.notification_shown_s
    tasks = {_THREADS, _TRIALS, CloneLongTask.RUN}
    page = list_jobs_page(tasks, 0, notifications_constants().jobs_read, str(user_id))
    ended = []
    for each_job in page.jobs:
        if (
            each_job.status is not JobStatus.RUNNING
            and (each_job.finished_at or 0) >= since
        ):
            ended.append(each_job)
    if not ended:
        return []
    accounts = drive_folders.targets(user_id)
    found = _long_clones(ended)
    for job in ended:
        notice = _job(job, accounts) if job.task != CloneLongTask.RUN else None
        if notice is not None:
            found.append(notice)
    return found


def read(reader: Reader) -> Notifications:
    now = time.time()
    found = _jobs(reader.user_id, now)
    if reader.chats:
        found += _reconnects(now) + _waits(now) + _chat_events(now)
    return Notifications(
        items=sorted(found, key=lambda found_item: found_item.at, reverse=True),
    )


def changed(user_id: int | None = None) -> None:
    try:
        get_redis().publish(
            _CHANNEL,
            notifications_constants().chats if user_id is None else str(user_id),
        )
    except RedisError:
        logger.warning(
            "notifications change of %s not sent",
            user_id or notifications_constants().chats,
            exc_info=True,
        )


class _Changes:
    def __init__(self) -> None:
        self.queues: set[asyncio.Queue[str]] = set()
        self.reader: asyncio.Task[None] | None = None

    async def _read(self) -> None:
        while True:
            try:
                async with subscriber() as redis, redis.pubsub() as pubsub:
                    await pubsub.subscribe(_CHANNEL)
                    async for message in pubsub.listen():
                        if message["type"] == "message":
                            for queue in self.queues:
                                queue.put_nowait(message["data"].decode())
            except Exception:
                logger.exception("notifications: subscription lost, subscribing again")
                await asyncio.sleep(notifications_constants().resubscribe_s)

    def join(self) -> asyncio.Queue[str]:
        queue: asyncio.Queue[str] = asyncio.Queue()
        self.queues.add(queue)
        loop = asyncio.get_running_loop()
        reader = self.reader
        if reader is None or reader.done() or reader.get_loop() is not loop:
            self.reader = loop.create_task(self._read())
        return queue

    def leave(self, queue: asyncio.Queue[str]) -> None:
        self.queues.discard(queue)
        if not self.queues and self.reader is not None:
            self.reader.cancel()
            self.reader = None


@lru_cache(maxsize=1)
def _changes() -> _Changes:
    return _Changes()


def _channels_of(reader: Reader) -> set[str]:
    own = str(reader.user_id)
    return {own, notifications_constants().chats} if reader.chats else {own}


async def _next_change_of(reader: Reader, queue: asyncio.Queue[str]) -> None:
    channels = _channels_of(reader)
    while True:
        seen = {await queue.get()}
        while not queue.empty():
            seen.add(queue.get_nowait())
        if seen & channels:
            return


async def updates(
    signed_in: Callable[[], Reader | None],
) -> AsyncIterator[Notifications]:
    changes = _changes()
    queue = changes.join()
    try:
        while (reader := await asyncio.to_thread(signed_in)) is not None:
            yield await asyncio.to_thread(read, reader)
            await _next_change_of(reader, queue)
    finally:
        changes.leave(queue)
