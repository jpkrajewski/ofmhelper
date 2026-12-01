# Copyright (C) 2026 jpkrajewski

import logging
import random
import time
from pathlib import Path

from rq.timeouts import JobTimeoutException

from ofmhelpers.cache import QueueName, active_job_ids, enqueue_to
from ofmhelpers.config import settings
from ofmhelpers.db.jobs.store import get_job, record_failure
from ofmhelpers.features.account.keys import Keys
from ofmhelpers.features.assets.store import assets_root_for_actor
from ofmhelpers.features.clone_long.application.chain_manager import ChainManager
from ofmhelpers.features.clone_long.application.piece_generator import PieceGenerator
from ofmhelpers.features.clone_long.application.video_assembler import VideoAssembler
from ofmhelpers.features.clone_long.application.workflow import (
    LongVideoWorkflow,
    resume_state,
)
from ofmhelpers.features.clone_long.constants import clone_long_constants
from ofmhelpers.features.clone_long.domain.enums import JobState
from ofmhelpers.features.clone_long.domain.exceptions import (
    AssemblyError,
    ProviderNotOfferedError,
    RegistrationError,
    TransientGenerationError,
    TransitionError,
)
from ofmhelpers.features.clone_long.domain.planner import VideoPlanner
from ofmhelpers.features.clone_long.domain.retry_policy import RetryDecider, RetryPolicy
from ofmhelpers.features.clone_long.infrastructure.asset_registry import AssetRegistry
from ofmhelpers.features.clone_long.infrastructure.ffmpeg import VideoTools
from ofmhelpers.features.clone_long.infrastructure.provider_gateway import (
    WanGenerationGateway,
    long_clone_target,
    long_clone_targets,
)
from ofmhelpers.features.clone_long.infrastructure.repository import (
    SqlWorkflowRepository,
    WorkflowRepository,
)
from ofmhelpers.features.clone_long.infrastructure.workspace import (
    Workspace,
    prune_stale,
)
from ofmhelpers.features.clone_long.pricing import rate
from ofmhelpers.features.jobs.runner import Deferred, run_job
from ofmhelpers.integrations.ai_providers import tasks
from ofmhelpers.integrations.ai_providers.registry import ProviderFactory
lazy from ofmhelpers.db.jobs.schema import ResultFile
lazy from ofmhelpers.features.clone_long.domain.models import JobRecord

logger = logging.getLogger(__name__)


def step_time_limit() -> int:
    long_clone = settings.clone_long
    return (
        settings.infra.rq_job_timeout_s
        + settings.aigen.video_poll_timeout_s
        + 3 * long_clone.ffmpeg_timeout_s
    )


def decider(
    max_attempts: int,
    initial_delay_s: float,
    max_delay_s: float,
    retryable: tuple[type[Exception], ...],
) -> RetryDecider:
    long_clone = settings.clone_long
    return RetryDecider(
        RetryPolicy(
            max_attempts=max_attempts,
            initial_delay_s=initial_delay_s,
            max_delay_s=max_delay_s,
            multiplier=long_clone.retry_multiplier,
            jitter=long_clone.retry_jitter,
        ),
        retryable,
        random.SystemRandom(),
    )


class LongVideoJob:
    def __init__(self, job_id: str, api_key: str, assets_root: Path) -> None:
        self.job_id = job_id
        self.api_key = api_key
        self.assets_root = assets_root
        self.repository: WorkflowRepository = SqlWorkflowRepository()

    def run(self) -> list[ResultFile] | Deferred:
        prune_stale(self.job_id, self.repository)
        job = self.repository.get(self.job_id)
        if job is None:
            self.repository.create(self.job_id, self.job_id)
            job = self.repository.get(self.job_id)
        if job is None:
            msg = f"clone-long {self.job_id} could not be opened"
            raise TransitionError(msg)
        if job.request.provider not in long_clone_targets():
            return self._not_offered(job)
        return self.workflow(job).execute(self.job_id, step_time_limit())

    def _not_offered(self, job: JobRecord) -> Deferred:
        reason = clone_long_constants().provider_gone
        if not job.state.runnable or not self.repository.claim(job, step_time_limit()):
            logger.info("clone-long %s: %s (left %s)", job.id, reason, job.state)
            return Deferred(claimed=False)
        job.error_code = JobState.FAILED.value
        job.error_message = reason
        self.repository.transition(job, JobState.FAILED)
        self.repository.release(job)
        raise ProviderNotOfferedError(reason)

    def workflow(self, job: JobRecord) -> LongVideoWorkflow:
        request = job.request
        long_clone = settings.clone_long
        target = long_clone_target(request.provider)
        tools = VideoTools(
            long_clone.ffmpeg_timeout_s,
            colour_match=request.colour_match,
            audio=request.audio,
        )
        workspace = Workspace(self.job_id, tools)
        gateway = WanGenerationGateway(
            ProviderFactory().create(request.provider, self.api_key),
            target,
            self.job_id,
        )
        return LongVideoWorkflow(
            self.repository,
            VideoPlanner(gateway.capabilities(), rate(request.provider)),
            PieceGenerator(
                self.repository,
                gateway,
                workspace,
                ChainManager(workspace),
                decider(
                    long_clone.piece_retry_attempts,
                    long_clone.piece_retry_initial_s,
                    long_clone.piece_retry_max_s,
                    (TransientGenerationError, JobTimeoutException),
                ),
            ),
            VideoAssembler(
                workspace,
                decider(
                    long_clone.assembly_retry_attempts,
                    long_clone.assembly_retry_initial_s,
                    long_clone.assembly_retry_max_s,
                    (AssemblyError, RegistrationError, JobTimeoutException),
                ),
            ),
            AssetRegistry(self.assets_root),
        )


def run_long_clone(
    job_id: str,
    api_key: str,
    assets_root: str,
) -> list[ResultFile] | Deferred:
    return LongVideoJob(job_id, api_key, Path(assets_root)).run()


def queue_step(job_id: str, api_key: str, assets_root: str) -> None:
    enqueue_to(
        QueueName.DEFAULT,
        run_job,
        (
            job_id,
            run_long_clone,
            {"job_id": job_id, "api_key": api_key, "assets_root": assets_root},
        ),
        job_timeout=step_time_limit(),
    )


def _remembered_key(job: JobRecord) -> str | None:
    piece = job.next_piece
    if piece is not None:
        remembered = tasks.recall(job.id, piece.slot)
        return remembered.api_key if remembered is not None else None
    made = tasks.of_job(job.id)
    return made[0].api_key if made else None


def key_for(job: JobRecord, owner_id: int | None, typed: str | None) -> str | None:
    remembered = _remembered_key(job)
    if remembered is not None:
        return remembered
    if owner_id is None:
        return typed or None
    request = job.request
    saved = Keys.of(owner_id).for_run(request.provider, request.model, typed or "")
    return saved or None


def _upcoming(job: JobRecord) -> JobState:
    return resume_state(job) if job.state == JobState.RETRY_WAIT else job.state


def _fail_for_key(repository: WorkflowRepository, job: JobRecord) -> None:
    reason = clone_long_constants().key_needed
    job.error_code = JobState.FAILED.value
    job.error_message = reason
    repository.transition(job, JobState.FAILED)
    record_failure(job.id, reason)
    logger.warning("clone-long %s: %s", job.id, reason)


def _carry_on(repository: WorkflowRepository, job_id: str, now: float) -> bool:
    job = repository.get(job_id)
    row = get_job(job_id)
    if job is None or row is None:
        logger.warning("clone-long %s: due but its rows are gone", job_id)
        return False
    if job.lease_until is not None and job.lease_until > now:
        return False
    api_key = key_for(job, row.user_id, None)
    repository.requeued(job, now + settings.clone_long.idle_s)
    if not api_key and _upcoming(job).needs_provider_key:
        _fail_for_key(repository, job)
        return False
    queue_step(job_id, api_key or "", str(assets_root_for_actor(row.actor)))
    logger.info("clone-long %s: step queued again (%s)", job_id, job.state)
    return True


def reconcile_long_clones() -> int:
    repository = SqlWorkflowRepository()
    now = time.time()
    in_line = active_job_ids() or set()
    queued = 0
    for job_id in repository.due(now, now - settings.clone_long.idle_s):
        if job_id in in_line:
            logger.info("clone-long %s: its step is still in the queue", job_id)
            continue
        try:
            if _carry_on(repository, job_id, now):
                queued += 1
        except Exception:
            logger.exception("clone-long %s: could not be carried on", job_id)
    return queued
