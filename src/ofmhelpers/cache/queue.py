# Copyright (C) 2026 jpkrajewski

import logging
from datetime import UTC, datetime
from typing import Any, Self
lazy from collections.abc import Callable

import logfire
from pydantic import BaseModel, ConfigDict, Field
from rq import Queue, Retry, Worker
from rq.job import Job, JobStatus, get_current_job

from ofmhelpers.cache.constants import cache_constants
from ofmhelpers.cache.redis import get_redis
from ofmhelpers.config import settings
from ofmhelpers.config.settings import JOB_QUEUES, QueueName

logger = logging.getLogger(__name__)


def get_queue(name: QueueName = QueueName.DEFAULT) -> Queue:
    return Queue(
        name.value,
        connection=get_redis(),
        default_timeout=settings.infra.rq_job_timeout_s,
        is_async=settings.infra.rq_async,
    )


class QueueJob(BaseModel):
    rq_job_id: str
    func: str | None
    queue: QueueName
    waited_s: float | None
    waiting: int

    @classmethod
    def taken(cls, job: Job, queue: Queue) -> Self:
        waited_s = None
        if job.enqueued_at is not None:
            waited = datetime.now(UTC) - job.enqueued_at
            waited_s = round(waited.total_seconds(), 1)
        return cls(
            rq_job_id=job.id,
            func=job.description,
            queue=QueueName(queue.name),
            waited_s=waited_s,
            waiting=queue.count,
        )


_IN_LINE = frozenset(
    {JobStatus.QUEUED, JobStatus.STARTED, JobStatus.DEFERRED, JobStatus.SCHEDULED},
)


class Line(BaseModel):
    model_config = ConfigDict(frozen=True)

    running: int = 0
    waiting: list[str] = Field(default_factory=list)

    def __contains__(self, job_id: str) -> bool:
        return job_id in self.waiting

    def ahead(self, job_id: str) -> int | None:
        places = []
        for i, waiting in enumerate(self.waiting):
            if waiting == job_id:
                places.append(i)
        return self.running + places[-1] if places else None


class JobQueue:
    def __init__(self, name: QueueName) -> None:
        self.name = name

    def put(  # noqa: PLR0913, PLR0917
        self,
        fn: Callable[..., Any],
        args: tuple[Any, ...] = (),
        kwargs: dict[str, Any] | None = None,
        job_timeout: int | None = None,
        retry: Retry | None = None,
        failure_ttl: int | None = None,
        *,
        at_front: bool = False,
    ) -> Job | None:
        kwargs = kwargs or {}
        if not settings.infra.rq_async:
            fn(*args, **kwargs)
            return None
        queue = get_queue(self.name)
        ahead = queue.started_job_registry.count + (0 if at_front else queue.count)
        rq_job = queue.enqueue(
            fn,
            *args,
            description=f"{fn.__module__}.{fn.__qualname__}",
            job_timeout=job_timeout or settings.infra.rq_job_timeout_s,
            retry=retry,
            failure_ttl=failure_ttl,
            at_front=at_front,
            **kwargs,
        )
        logfire.info(
            "queue {queue}: {func} in line, {ahead} ahead",
            queue=self.name.value,
            func=fn.__qualname__,
            ahead=ahead,
            rq_job_id=rq_job.id,
        )
        return rq_job

    def put_once(
        self,
        key: str,
        fn: Callable[..., Any],
        args: tuple[Any, ...] = (),
    ) -> bool:
        if not settings.infra.rq_async:
            fn(*args)
            return True
        queue = get_queue(self.name)
        before = queue.fetch_job(key)
        if before is not None and before.get_status() in _IN_LINE:
            return False
        queue.enqueue(
            fn,
            *args,
            job_id=key,
            description=f"{fn.__module__}.{fn.__qualname__}",
            result_ttl=0,
            failure_ttl=cache_constants().once_failure_ttl_s,
        )
        return True

    def drop(self, job_id: str) -> bool:
        if not settings.infra.rq_async:
            return False
        try:
            queue = get_queue(self.name)
            waiting = Job.fetch_many(queue.get_job_ids(), connection=get_redis())
            for rq_job in waiting:
                if rq_job is None or not rq_job.args or str(rq_job.args[0]) != job_id:
                    continue
                if not queue.remove(rq_job):
                    return False
                rq_job.delete(remove_from_queue=False)
                return True
        except Exception:
            logger.warning(
                "could not drop %s from %s",
                job_id,
                self.name,
                exc_info=True,
            )
        return False

    def line(self) -> Line:
        if not settings.infra.rq_async:
            return Line()
        try:
            queue = get_queue(self.name)
            running = queue.started_job_registry.count
            waiting = Job.fetch_many(queue.get_job_ids(), connection=get_redis())
            ids = []
            for waiting_item in waiting:
                if waiting_item is not None and waiting_item.args:
                    ids.append(str(waiting_item.args[0]))
        except Exception:
            logger.warning("could not read queue %s", self.name, exc_info=True)
            return Line()
        return Line(running=running, waiting=ids)


def active_job_ids() -> set[str] | None:
    if not settings.infra.rq_async:
        return None
    try:
        redis = get_redis()
        rq_ids: list[str] = []
        for name in JOB_QUEUES:
            queue = get_queue(name)
            rq_ids += queue.get_job_ids()
            rq_ids += queue.intermediate_queue.get_job_ids()
        for worker in Worker.all(connection=redis):
            current = worker.get_current_job_id()
            if current is not None:
                rq_ids.append(current)
        rq_jobs = Job.fetch_many(rq_ids, connection=redis)
        unique_strs: set[str] = set()
        for rq_job in rq_jobs:
            if rq_job is not None and rq_job.args:
                unique_strs.add(str(rq_job.args[0]))
    except Exception:
        logger.warning("could not read the queue's active jobs", exc_info=True)
        return None
    else:
        return unique_strs


class QueueLoad(BaseModel):
    name: str
    workers: int
    busy: int
    waiting: int
    failed: int
    oldest_wait_s: float | None


def _waited_s(queue: Queue) -> float | None:
    first = queue.get_job_ids(0, 1)
    job = Job.fetch_many(first, connection=get_redis())[0] if first else None
    if job is None or job.enqueued_at is None:
        return None
    enqueued_at = job.enqueued_at
    enqueued_at = enqueued_at if enqueued_at.tzinfo else enqueued_at.replace(tzinfo=UTC)
    return (datetime.now(UTC) - enqueued_at).total_seconds()


def queue_loads() -> list[QueueLoad]:
    try:
        workers = Worker.all(connection=get_redis())
        loads = []
        for name in QueueName:
            queue = get_queue(name)
            mine = []
            for worker in workers:
                if name.value in worker.queue_names():
                    mine.append(worker)
            loads.append(
                QueueLoad(
                    name=name.value,
                    workers=len(mine),
                    busy=sum(1 for w in mine if w.get_state() == "busy"),
                    waiting=queue.count,
                    failed=queue.failed_job_registry.count,
                    oldest_wait_s=_waited_s(queue),
                ),
            )
    except Exception:
        logger.warning("could not read the queues", exc_info=True)
        return []
    return loads


class RunningJob(BaseModel):
    model_config = ConfigDict(frozen=True)

    queue: QueueName
    timeout: int | None = None


def running_job() -> RunningJob | None:
    job = get_current_job()
    if job is None:
        return None
    timeout = None if job.timeout is None else int(job.timeout)
    return RunningJob(queue=QueueName(job.origin), timeout=timeout)


def enqueue(
    fn: Callable[..., Any],
    args: tuple[Any, ...] = (),
    kwargs: dict[str, Any] | None = None,
    job_timeout: int | None = None,
) -> Job | None:
    return JobQueue(name=QueueName.DEFAULT).put(
        fn,
        args,
        kwargs,
        job_timeout=job_timeout,
    )


def enqueue_to(  # noqa: PLR0913
    queue: QueueName,
    fn: Callable[..., Any],
    args: tuple[Any, ...] = (),
    kwargs: dict[str, Any] | None = None,
    job_timeout: int | None = None,
    *,
    at_front: bool = False,
) -> Job | None:
    return JobQueue(name=queue).put(
        fn,
        args,
        kwargs,
        job_timeout=job_timeout,
        at_front=at_front,
    )
