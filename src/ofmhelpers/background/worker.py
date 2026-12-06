# Copyright (C) 2026 jpkrajewski

import argparse
import logging
import multiprocessing
import os
import signal
import sys
from multiprocessing.connection import wait
from typing import override
lazy from collections.abc import Sequence
lazy from multiprocessing.process import BaseProcess
lazy from types import FrameType, ModuleType

import google.genai
import googleapiclient.discovery
import logfire
import numpy as np
import yt_dlp
from rq import Worker
from rq.worker import DequeueStrategy
from rq.worker_pool import WorkerPool
lazy from rq import Queue
lazy from rq.executions import Execution
lazy from rq.job import Job

from ofmhelpers.acting import Acting, Via, acting
from ofmhelpers.background import recovery, sweeps
from ofmhelpers.cache import QueueJob, QueueName, get_redis
from ofmhelpers.config import settings
from ofmhelpers.features.accounts import tracker as accounts_tracker
from ofmhelpers.features.character_sheet import service as character_sheet_service
from ofmhelpers.features.clone import service as clone_service
from ofmhelpers.features.clone_links import review as clone_links_review
from ofmhelpers.features.clone_links import service as clone_links_service
from ofmhelpers.features.clone_long.jobs import handlers as clone_long_handlers
from ofmhelpers.features.cookies import service as cookies_service
from ofmhelpers.features.distribution import sweep as distribution_sweep
from ofmhelpers.features.downloads import clean as downloads_clean
from ofmhelpers.features.downloads import links as downloads_links
from ofmhelpers.features.edit import service as edit_service
from ofmhelpers.features.events import bus as events_bus
from ofmhelpers.features.events import dispatch as events_dispatch
from ofmhelpers.features.fakes import install_fakes
from ofmhelpers.features.generate import service as generate_service
from ofmhelpers.features.handmade import service as handmade_service
from ofmhelpers.features.jobs import restart as jobs_restart
from ofmhelpers.features.jobs import runner as jobs_runner
from ofmhelpers.features.links import page as links_page
from ofmhelpers.features.links import sync as links_sync
from ofmhelpers.features.pictures import service as pictures_service
from ofmhelpers.features.previews import backfill as previews_backfill
from ofmhelpers.features.reels import watch as reels_watch
from ofmhelpers.features.reports import asks as reports_asks
from ofmhelpers.features.repurpose import service as repurpose_service
from ofmhelpers.features.storage import jobs as storage_jobs
from ofmhelpers.features.storage import service as storage_service
from ofmhelpers.features.threads import service as threads_service
from ofmhelpers.features.trials import folder as trials_folder
from ofmhelpers.features.trials import posted as trials_posted
from ofmhelpers.features.uniqify import service as uniqify_service
from ofmhelpers.features.viral import page as viral_page
from ofmhelpers.integrations.ai_providers import registry as ai_provider_registry
from ofmhelpers.integrations.llm import registry as llm_registry
from ofmhelpers.log import configure_logging
from ofmhelpers.monitoring.sentry import configure_sentry
from ofmhelpers.monitoring.telemetry import configure_telemetry, flush_telemetry

logger = logging.getLogger("ofmhelpers.background.worker")


class ConfiguredWorker(Worker):
    @override
    def work(
        self,
        burst: bool = False,
        logging_level: str | None = None,
        date_format: str = "%H:%M:%S",
        log_format: str = "%(asctime)s %(message)s",
        max_jobs: int | None = None,
        max_idle_time: int | None = None,
        with_scheduler: bool = False,
        dequeue_strategy: DequeueStrategy = DequeueStrategy.DEFAULT,
    ) -> bool:
        configure_telemetry("ascend-worker")
        configure_sentry("ascend-worker")
        configure_logging()
        install_fakes()
        return super().work(
            burst,
            logging_level,
            date_format,
            log_format,
            max_jobs,
            max_idle_time,
            with_scheduler,
            dequeue_strategy,
        )

    @override
    def perform_job(self, job: Job, queue: Queue, execution: Execution) -> bool:
        taken = QueueJob.taken(job, queue)
        try:
            with logfire.span(
                "rq {func}",
                func=taken.func,
                rq_job_id=taken.rq_job_id,
                queue=str(taken.queue),
                waited_s=taken.waited_s,
                waiting=taken.waiting,
            ) as span:
                performed = super().perform_job(job, queue, execution)
                if not performed:
                    span.set_level("error")
                return performed
        finally:
            flush_telemetry()


def _preload_jobs() -> None:
    loaded: tuple[ModuleType, ...] = (
        google.genai,
        googleapiclient.discovery,
        np,
        yt_dlp,
        recovery,
        sweeps,
        accounts_tracker,
        character_sheet_service,
        clone_service,
        clone_links_review,
        clone_links_service,
        clone_long_handlers,
        cookies_service,
        distribution_sweep,
        downloads_clean,
        downloads_links,
        edit_service,
        events_bus,
        events_dispatch,
        generate_service,
        handmade_service,
        jobs_restart,
        jobs_runner,
        links_page,
        links_sync,
        pictures_service,
        previews_backfill,
        reels_watch,
        reports_asks,
        repurpose_service,
        storage_jobs,
        storage_service,
        threads_service,
        trials_folder,
        trials_posted,
        uniqify_service,
        viral_page,
        ai_provider_registry,
        llm_registry,
    )
    logger.info("worker: %d job modules loaded before forking", len(loaded))


class QueueWorkers:
    def __init__(self, queue: QueueName) -> None:
        self.queue = queue

    def run(self) -> None:
        config = settings.infra.queues[self.queue]
        logger.info(
            "starting rq worker-pool: %d workers, queue=%r, priority=%s",
            config.workers,
            self.queue.value,
            config.priority.name,
        )
        os.nice(config.priority)
        _preload_jobs()
        WorkerPool(
            [self.queue.value],
            connection=get_redis(),
            num_workers=config.workers,
            worker_class=ConfiguredWorker,
        ).start()


class QueueGroup:
    def __init__(self, queues: list[QueueName]) -> None:
        self.queues = queues

    def run(self) -> None:
        _preload_jobs()
        fork = multiprocessing.get_context("fork")
        pools = []
        for queue in self.queues:
            pools.append(
                fork.Process(
                    target=QueueWorkers(queue).run,
                    name=f"pool {queue.value}",
                ),
            )
        for pool in pools:
            pool.start()
        asked = False

        def stop(signum: int, _frame: FrameType | None) -> None:
            nonlocal asked
            asked = True
            _signal_all(pools, signum)

        signal.signal(signal.SIGTERM, stop)
        signal.signal(signal.SIGINT, stop)
        sentinels = []
        for each_pool in pools:
            sentinels.append(each_pool.sentinel)
        wait(sentinels)
        if not asked:
            logger.error("a worker pool ended by itself: stopping the others")
            _signal_all(pools, signal.SIGTERM)
        for pool in pools:
            pool.join()
        sys.exit(0 if asked else 1)


def _signal_all(pools: Sequence[BaseProcess], signum: int) -> None:
    for pool in pools:
        if pool.pid is not None and pool.is_alive():
            os.kill(pool.pid, signum)


def main() -> None:
    configure_telemetry("ascend-worker")
    configure_sentry("ascend-worker")
    configure_logging()
    parser = argparse.ArgumentParser(prog="ofmhelpers.background.worker")
    parser.add_argument("queue", nargs="*", type=QueueName, choices=list(QueueName))
    queues = parser.parse_args().queue or [QueueName.DEFAULT]
    names = ",".join(q.value for q in queues)
    with acting(Acting(via=Via.WORKER, ref=f"worker {names}")):
        if len(queues) == 1:
            QueueWorkers(queues[0]).run()
        else:
            QueueGroup(queues).run()


if __name__ == "__main__":
    main()
