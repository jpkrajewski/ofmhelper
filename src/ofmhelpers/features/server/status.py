# Copyright (C) 2026 jpkrajewski

import logging
import time
from datetime import timedelta
from pathlib import Path

from sqlalchemy.exc import SQLAlchemyError

from ofmhelpers.cache.queue import QueueLoad, queue_loads
from ofmhelpers.cache.redis import used_bytes
from ofmhelpers.config import settings
from ofmhelpers.db.database.store import database_bytes
from ofmhelpers.db.jobs.store import running_jobs
from ofmhelpers.db.users.store import list_users
from ofmhelpers.features.server import host
from ofmhelpers.features.server.models import Host, RunningJob, ServerStatus

logger = logging.getLogger(__name__)


def duration(seconds: float) -> str:
    minute = timedelta(minutes=1).total_seconds()
    hour = timedelta(hours=1).total_seconds()
    day = timedelta(days=1).total_seconds()
    if seconds < minute:
        return f"{seconds:.0f} s"
    if seconds < hour:
        return f"{seconds / minute:.0f} min"
    if seconds < day:
        return f"{seconds / hour:.1f} h"
    return f"{seconds / day:.0f} d"


def _database() -> int | None:
    try:
        return database_bytes()
    except SQLAlchemyError:
        logger.warning("could not read the database size", exc_info=True)
        return None


def _jobs() -> list[RunningJob]:
    who = {}
    for user in list_users():
        who[str(user.id)] = user.email
    now = time.time()
    jobs = sorted(running_jobs(), key=lambda j: j.created_at)
    running_jobs_2: list[RunningJob] = []
    for job in jobs:
        running_jobs_2.append(
            RunningJob(
                task=job.task,
                who=who.get(job.actor or "", job.actor or "system"),
                running_s=now - job.created_at,
            ),
        )
    return running_jobs_2


def _queue_problems(queues: list[QueueLoad], wait_warn_s: float) -> list[str]:
    found: list[str] = []
    for queue in queues:
        if queue.waiting and not queue.workers:
            found.append(
                f"Queue {queue.name}: {queue.waiting} waiting, no worker running",
            )
        elif queue.oldest_wait_s is not None and queue.oldest_wait_s >= wait_warn_s:
            found.append(
                f"Queue {queue.name}: {queue.waiting} waiting, first one for "
                f"{duration(queue.oldest_wait_s)}",
            )
    return found


def problems(box: Host, queues: list[QueueLoad], jobs: list[RunningJob]) -> list[str]:
    cfg = settings.server
    found: list[str] = []
    if box.cpu_percent >= cfg.warn_percent:
        found.append(f"CPU {box.cpu_percent:.0f}% busy")
    if box.load[0] > box.cpus:
        found.append(
            f"Load {box.load[0]:.1f} on {box.cpus} CPUs: work is waiting for CPU",
        )
    if box.memory.percent >= cfg.warn_percent:
        found.append(f"RAM {box.memory.percent:.0f}% used")
    if box.disk.percent >= cfg.warn_percent:
        found.append(f"Disk {box.disk.percent:.0f}% full")
    found.extend(_queue_problems(queues, cfg.wait_warn_s))
    slow = []
    for job in jobs:
        if job.running_s >= cfg.run_warn_s:
            slow.append(job)
    if slow:
        found.append(
            f"{len(slow)} job{'s' if len(slow) > 1 else ''} running over "
            f"{duration(cfg.run_warn_s)}",
        )
    return found


def server_status() -> ServerStatus:
    uploads = Path(settings.infra.uploads_root)
    box = host.host(uploads, settings.server.cpu_sample_s)
    queues = queue_loads()
    jobs = _jobs()
    return ServerStatus(
        host=box,
        folders=host.folders(uploads),
        database_bytes=_database(),
        redis_bytes=used_bytes(),
        queues=queues,
        jobs=jobs[: settings.server.jobs_shown],
        problems=problems(box, queues, jobs),
    )
