# Copyright (C) 2026 jpkrajewski

import logging
import time
import uuid
from abc import ABC, abstractmethod
from typing import override

from ofmhelpers.db.jobs.store import get_job
from ofmhelpers.db.video_jobs import store
from ofmhelpers.db.video_jobs.schema import StoredVideoJob, StoredVideoPiece
from ofmhelpers.features.clone_long.domain.enums import JobState, PieceState
from ofmhelpers.features.clone_long.domain.exceptions import (
    LeaseLostError,
    TransitionError,
)
from ofmhelpers.features.clone_long.domain.models import (
    JobRecord,
    PieceRecord,
    VideoPlan,
    VideoRequest,
)
from ofmhelpers.features.clone_long.domain.transitions import transitions

logger = logging.getLogger(__name__)


class WorkflowRepository(ABC):
    @abstractmethod
    def create(self, job_id: str, correlation_id: str | None) -> None: ...

    @abstractmethod
    def get(self, job_id: str) -> JobRecord | None: ...

    @abstractmethod
    def for_jobs(self, job_ids: list[str]) -> list[JobRecord]: ...

    @abstractmethod
    def transition(self, job: JobRecord, state: JobState) -> None: ...

    @abstractmethod
    def save(self, job: JobRecord) -> None: ...

    @abstractmethod
    def save_piece(self, job: JobRecord, piece: PieceRecord) -> None: ...

    @abstractmethod
    def move_piece(
        self,
        job: JobRecord,
        piece: PieceRecord,
        state: PieceState,
    ) -> None: ...

    @abstractmethod
    def claim(self, job: JobRecord, lease_s: int) -> bool: ...

    @abstractmethod
    def release(self, job: JobRecord) -> None: ...

    @abstractmethod
    def requeued(self, job: JobRecord, next_check_at: float) -> None: ...

    @abstractmethod
    def due(self, now: float, idle_before: float) -> list[str]: ...


class SqlWorkflowRepository(WorkflowRepository):
    @override
    def create(self, job_id: str, correlation_id: str | None) -> None:
        store.create(job_id, JobState.PENDING, correlation_id)

    @override
    def get(self, job_id: str) -> JobRecord | None:
        found = self.for_jobs([job_id])
        return found[0] if found else None

    @override
    def for_jobs(self, job_ids: list[str]) -> list[JobRecord]:
        records: list[JobRecord] = []
        for stored in store.for_jobs(job_ids):
            job = get_job(stored.job_id)
            if job is None:
                continue
            records.append(_record(stored, VideoRequest.model_validate(job.params)))
        return records

    @override
    def transition(self, job: JobRecord, state: JobState) -> None:
        transitions().check_job(job.state, state)
        before = job.state
        job.state = state
        self.save(job)
        logger.info(
            "clone-long %s: %s -> %s",
            job.id,
            before,
            state,
            extra={
                "job_id": job.id,
                "state": state.value,
                "correlation_id": job.correlation_id,
            },
        )

    @override
    def save(self, job: JobRecord) -> None:
        self._write(job, job.lease_token)

    def _write(self, job: JobRecord, held_token: str | None) -> None:
        if store.save(_stored(job), job.version, held_token):
            job.version += 1
            return
        if held_token is not None:
            msg = f"clone-long {job.id} lost its lease"
            raise LeaseLostError(msg)
        msg = f"clone-long {job.id} was changed by someone else"
        raise TransitionError(msg)

    @override
    def save_piece(self, job: JobRecord, piece: PieceRecord) -> None:
        if not store.save_piece(_stored_piece(job.id, piece), job.lease_token):
            msg = f"clone-long {job.id} lost its lease while saving piece {piece.index}"
            raise LeaseLostError(msg)

    @override
    def move_piece(self, job: JobRecord, piece: PieceRecord, state: PieceState) -> None:
        transitions().check_piece(piece.state, state)
        before = piece.state
        piece.state = state
        self.save_piece(job, piece)
        logger.info(
            "clone-long %s piece %d: %s -> %s",
            job.id,
            piece.index,
            before,
            state,
            extra={
                "job_id": job.id,
                "piece_index": piece.index,
                "attempt": piece.attempts,
                "state": state.value,
                "correlation_id": job.correlation_id,
            },
        )

    @override
    def claim(self, job: JobRecord, lease_s: int) -> bool:
        now = time.time()
        if job.lease_until is not None and job.lease_until > now:
            return False
        held = job.lease_token
        job.lease_until = now + lease_s
        job.lease_token = uuid.uuid4().hex
        try:
            self._write(job, held)
        except TransitionError, LeaseLostError:
            logger.info("clone-long %s: another worker took it", job.id, exc_info=True)
            return False
        stored = store.get(job.id)
        if stored is None:
            msg = f"clone-long {job.id} was removed while it was taken"
            raise TransitionError(msg)
        job.pieces = _pieces(stored)
        return True

    @override
    def release(self, job: JobRecord) -> None:
        held = job.lease_token
        job.lease_until = None
        job.lease_token = None
        self._write(job, held)

    @override
    def requeued(self, job: JobRecord, next_check_at: float) -> None:
        job.next_retry_at = next_check_at
        self.release(job)

    @override
    def due(self, now: float, idle_before: float) -> list[str]:
        active: list[str] = [
            JobState.PENDING,
            JobState.VALIDATING,
            JobState.PLANNING,
            JobState.GENERATING,
            JobState.ASSEMBLING,
            JobState.REGISTERING,
        ]
        return store.due(now, JobState.RETRY_WAIT, active, idle_before)


def _pieces(stored: StoredVideoJob) -> list[PieceRecord]:
    pieces: list[PieceRecord] = []
    for piece in stored.pieces:
        record = PieceRecord(
            index=piece.index,
            state=PieceState(piece.state),
            attempts=piece.attempts,
            provider_task_id=piece.provider_task_id,
            input_path=piece.input_path,
            output_path=piece.output_path,
            last_error=piece.last_error,
            next_retry_at=piece.next_retry_at,
        )
        pieces.append(record)
    return pieces


def _record(stored: StoredVideoJob, request: VideoRequest) -> JobRecord:
    plan = VideoPlan.model_validate(stored.plan) if stored.plan is not None else None
    return JobRecord(
        id=stored.job_id,
        state=JobState(stored.state),
        request=request,
        plan=plan,
        pieces=_pieces(stored),
        attempts=stored.attempts,
        error_code=stored.error_code,
        error_message=stored.error_message,
        output_path=stored.output_path,
        assembled_pieces=stored.assembled_pieces,
        next_retry_at=stored.next_retry_at,
        lease_until=stored.lease_until,
        lease_token=stored.lease_token,
        version=stored.version,
        correlation_id=stored.correlation_id,
        created_at=stored.created_at,
        updated_at=stored.updated_at,
        started_at=stored.started_at,
        finished_at=stored.finished_at,
    )


def _stored(job: JobRecord) -> StoredVideoJob:
    return StoredVideoJob(
        job_id=job.id,
        state=job.state,
        plan=job.plan.model_dump(mode="json") if job.plan is not None else None,
        attempts=job.attempts,
        error_code=job.error_code,
        error_message=job.error_message,
        output_path=job.output_path,
        assembled_pieces=job.assembled_pieces,
        next_retry_at=job.next_retry_at,
        lease_until=job.lease_until,
        lease_token=job.lease_token,
        version=job.version,
        correlation_id=job.correlation_id,
        started_at=job.started_at,
        finished_at=job.finished_at,
    )


def _stored_piece(job_id: str, piece: PieceRecord) -> StoredVideoPiece:
    return StoredVideoPiece(
        job_id=job_id,
        index=piece.index,
        state=piece.state,
        attempts=piece.attempts,
        provider_task_id=piece.provider_task_id,
        input_path=piece.input_path,
        output_path=piece.output_path,
        last_error=piece.last_error,
        next_retry_at=piece.next_retry_at,
    )
