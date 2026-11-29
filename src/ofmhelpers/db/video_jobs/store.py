# Copyright (C) 2026 jpkrajewski

from functools import lru_cache

from ofmhelpers.db.video_jobs.repository import VideoJobRepository
lazy from ofmhelpers.db.video_jobs.schema import StoredVideoJob, StoredVideoPiece


@lru_cache(maxsize=1)
def _repository() -> VideoJobRepository:
    return VideoJobRepository()


def create(job_id: str, state: str, correlation_id: str | None) -> None:
    _repository().create(job_id, state, correlation_id)


def get(job_id: str) -> StoredVideoJob | None:
    return _repository().get(job_id)


def for_jobs(job_ids: list[str]) -> list[StoredVideoJob]:
    return _repository().for_jobs(job_ids)


def save(
    job: StoredVideoJob,
    expected_version: int,
    expected_token: str | None,
) -> bool:
    return _repository().save(job, expected_version, expected_token)


def save_piece(piece: StoredVideoPiece, lease_token: str | None) -> bool:
    return _repository().save_piece(piece, lease_token)


def due(now: float, waiting: str, active: list[str], idle_before: float) -> list[str]:
    return _repository().due(now, waiting, active, idle_before)
