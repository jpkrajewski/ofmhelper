# Copyright (C) 2026 jpkrajewski

import logging
import time
from pathlib import Path

from ofmhelpers.db.jobs.schema import ResultFile
from ofmhelpers.features.clone_long.constants import clone_long_constants
from ofmhelpers.features.clone_long.domain.enums import JobState, PieceState
from ofmhelpers.features.clone_long.domain.models import JobRecord, PieceRecord
from ofmhelpers.features.clone_long.domain.transitions import transitions
from ofmhelpers.features.clone_long.errors import (
    GenerationError,
    GenerationRefusedError,
    LeaseLostError,
    PlanningError,
    SubmitMaybeMadeError,
    TransitionError,
)
from ofmhelpers.features.jobs.runner import Deferred
lazy from ofmhelpers.features.clone_long.application.piece_generator import (
    PieceGenerator,
)
lazy from ofmhelpers.features.clone_long.application.video_assembler import (
    VideoAssembler,
)
lazy from ofmhelpers.features.clone_long.domain.planner import VideoPlanner
lazy from ofmhelpers.features.clone_long.domain.retry_policy import RetryDecider
lazy from ofmhelpers.features.clone_long.infrastructure.asset_registry import (
    AssetRegistry,
)
lazy from ofmhelpers.features.clone_long.infrastructure.repository import (
    WorkflowRepository,
)

logger = logging.getLogger(__name__)


def resume_state(job: JobRecord) -> JobState:
    if job.unjoined:
        return JobState.ASSEMBLING
    if job.next_piece is not None:
        return JobState.GENERATING
    return JobState.REGISTERING


def result_of(job: JobRecord) -> list[ResultFile]:
    if job.output_path is None:
        return []
    output = Path(job.output_path)
    return [ResultFile(name=output.name, path=str(output))]


class LongVideoWorkflow:
    def __init__(
        self,
        repository: WorkflowRepository,
        planner: VideoPlanner,
        generator: PieceGenerator,
        assembler: VideoAssembler,
        registry: AssetRegistry,
    ) -> None:
        self.repository = repository
        self.planner = planner
        self.generator = generator
        self.assembler = assembler
        self.registry = registry

    def execute(self, job_id: str, lease_s: int) -> list[ResultFile] | Deferred:
        job = self.repository.get(job_id)
        if job is None:
            msg = f"clone-long {job_id} has no workflow"
            raise TransitionError(msg)
        if job.state == JobState.SUCCEEDED:
            return result_of(job)
        if not job.state.runnable:
            logger.info("clone-long %s: nothing to run in %s", job.id, job.state)
            return Deferred(claimed=False)
        if not self.repository.claim(job, lease_s):
            logger.info("clone-long %s: another worker holds it", job.id)
            return Deferred(claimed=False)
        try:
            return self._advance(job)
        except LeaseLostError:
            logger.warning("clone-long %s: lease lost mid-step", job.id, exc_info=True)
            return Deferred(claimed=False)
        except GenerationRefusedError as error:
            self._stop(job, JobState.REFUSED, PieceState.REFUSED, error)
            raise
        except PlanningError as error:
            self._stop(job, JobState.FAILED, piece_state=None, error=error)
            raise
        except Exception as error:
            job.attempts += 1
            attempts = job.attempts
            retried = self._decider_for(error).should_retry(error, attempts)
            if not retried or not _may_wait(job):
                self._stop(job, JobState.FAILED, PieceState.FAILED, error)
                raise
            return self._wait(job, error, attempts)

    def _advance(self, job: JobRecord) -> list[ResultFile] | Deferred:
        if job.state == JobState.RETRY_WAIT:
            self.repository.transition(job, resume_state(job))
        if job.state in (JobState.PENDING, JobState.VALIDATING, JobState.PLANNING):
            self._plan(job)
        if job.state == JobState.GENERATING:
            piece = job.next_piece
            if piece is not None and not job.unjoined:
                self.generator.generate(job, piece)
                job.attempts = 0
            self.repository.transition(job, JobState.ASSEMBLING)
        if job.state == JobState.ASSEMBLING:
            return self._assemble(job)
        if job.state == JobState.REGISTERING:
            return self._register(job)
        return Deferred()

    def _plan(self, job: JobRecord) -> None:
        if job.state == JobState.PENDING:
            self.repository.transition(job, JobState.VALIDATING)
        if job.state == JobState.VALIDATING:
            self.planner.validate(job.request)
            self.repository.transition(job, JobState.PLANNING)
        plan = self.planner.plan(job.request)
        job.plan = plan
        job.started_at = job.started_at or time.time()
        stored: set[int] = set()
        for piece in job.pieces:
            stored.add(piece.index)
        for piece_plan in plan.pieces:
            if piece_plan.index in stored:
                continue
            missing = PieceRecord(index=piece_plan.index)
            self.repository.save_piece(job, missing)
            job.pieces.append(missing)
        logger.info(
            "clone-long %s: planned %d pieces, $%.2f",
            job.id,
            plan.count,
            plan.estimated_usd,
            extra={"job_id": job.id, "correlation_id": job.correlation_id},
        )
        self.repository.transition(job, JobState.GENERATING)

    def _assemble(self, job: JobRecord) -> list[ResultFile] | Deferred:
        broken = self.assembler.broken(job)
        if broken:
            for piece in broken:
                piece.output_path = None
                again = (
                    PieceState.DOWNLOADING
                    if piece.provider_task_id is not None
                    else PieceState.PENDING
                )
                self.repository.move_piece(job, piece, again)
            self.repository.transition(job, JobState.GENERATING)
            return self._advance(job)
        self.assembler.assemble(job)
        job.attempts = 0
        if not job.all_generated:
            self.repository.transition(job, JobState.AWAITING_CONTINUE)
            self.repository.release(job)
            return result_of(job)
        self.repository.transition(job, JobState.REGISTERING)
        return self._register(job)

    def _register(self, job: JobRecord) -> list[ResultFile]:
        if job.output_path is None:
            msg = f"clone-long {job.id} has nothing joined to register"
            raise TransitionError(msg)
        result = self.registry.register(Path(job.output_path))
        job.finished_at = time.time()
        job.error_code = None
        job.error_message = None
        self.repository.transition(job, JobState.SUCCEEDED)
        self.repository.release(job)
        return [result]

    def _wait(self, job: JobRecord, error: Exception, attempts: int) -> Deferred:
        piece = job.next_piece if job.state == JobState.GENERATING else None
        retry_at = time.time() + self._decider_for(error).delay(attempts)
        if piece is not None and _may(piece, PieceState.RETRY_WAIT):
            piece.next_retry_at = retry_at
            piece.last_error = str(error)
            self.repository.move_piece(job, piece, PieceState.RETRY_WAIT)
        job.next_retry_at = retry_at
        job.error_code = JobState.RETRY_WAIT.value
        job.error_message = str(error)
        self.repository.transition(job, JobState.RETRY_WAIT)
        self.repository.release(job)
        logger.warning(
            "clone-long %s: retry %d at %.0f: %s",
            job.id,
            attempts,
            retry_at,
            error,
            exc_info=error,
            extra={
                "job_id": job.id,
                "piece_index": piece.index if piece is not None else None,
                "attempt": attempts,
                "state": JobState.RETRY_WAIT.value,
                "correlation_id": job.correlation_id,
            },
        )
        return Deferred()

    def _decider_for(self, error: Exception) -> RetryDecider:
        if isinstance(error, GenerationError):
            return self.generator.decider
        return self.assembler.decider

    def _stop(
        self,
        job: JobRecord,
        state: JobState,
        piece_state: PieceState | None,
        error: Exception,
    ) -> None:
        piece = job.next_piece if job.state == JobState.GENERATING else None
        try:
            if (
                piece is not None
                and piece_state is not None
                and _may(piece, piece_state)
            ):
                piece.last_error = str(error)
                self.repository.move_piece(job, piece, piece_state)
            job.error_code = (
                clone_long_constants().maybe_made_code
                if isinstance(error, SubmitMaybeMadeError)
                else state.value
            )
            job.error_message = str(error)
            self.repository.transition(job, state)
        except Exception:
            logger.exception("clone-long %s: could not record %s", job.id, state)
        try:
            self.repository.release(job)
        except Exception:
            logger.exception("clone-long %s: could not release its lease", job.id)
        logger.warning(
            "clone-long %s stopped %s: %s",
            job.id,
            state,
            error,
            extra={
                "job_id": job.id,
                "piece_index": piece.index if piece is not None else None,
                "state": state.value,
                "correlation_id": job.correlation_id,
            },
        )


def _may(piece: PieceRecord, state: PieceState) -> bool:
    return state in transitions().piece[piece.state]


def _may_wait(job: JobRecord) -> bool:
    return JobState.RETRY_WAIT in transitions().job[job.state]
