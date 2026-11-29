# Copyright (C) 2026 jpkrajewski

from datetime import UTC, datetime

from pydantic import TypeAdapter
from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert

from ofmhelpers.db.models import VideoJobRow, VideoPieceRow
from ofmhelpers.db.session import session_scope
from ofmhelpers.db.video_jobs.schema import StoredVideoJob, StoredVideoPiece


def _moment(seconds: float | None) -> datetime | None:
    if seconds is None:
        return None
    return datetime.fromtimestamp(seconds, UTC)


def _pieces_of(job_ids: list[str]) -> list[StoredVideoPiece]:
    piece = VideoPieceRow
    with session_scope() as s:
        rows = s.execute(
            select(piece)
            .where(piece.job_id.in_(job_ids))
            .order_by(piece.job_id, piece.index),
        ).scalars()
        return TypeAdapter(list[StoredVideoPiece]).validate_python(
            list(rows),
            from_attributes=True,
        )


class VideoJobRepository:
    def create(self, job_id: str, state: str, correlation_id: str | None) -> None:
        with session_scope() as s:
            s.execute(
                insert(VideoJobRow)
                .values(job_id=job_id, state=state, correlation_id=correlation_id)
                .on_conflict_do_nothing(index_elements=[VideoJobRow.job_id]),
            )

    def get(self, job_id: str) -> StoredVideoJob | None:
        found = self.for_jobs([job_id])
        return found[0] if found else None

    def for_jobs(self, job_ids: list[str]) -> list[StoredVideoJob]:
        if not job_ids:
            return []
        with session_scope() as s:
            rows = s.execute(
                select(VideoJobRow).where(VideoJobRow.job_id.in_(job_ids)),
            ).scalars()
            jobs = TypeAdapter(list[StoredVideoJob]).validate_python(
                list(rows),
                from_attributes=True,
            )
        pieces = _pieces_of(job_ids)
        for job in jobs:
            for piece in pieces:
                if piece.job_id == job.job_id:
                    job.pieces.append(piece)
        return jobs

    def save(
        self,
        job: StoredVideoJob,
        expected_version: int,
        expected_token: str | None,
    ) -> bool:
        row = VideoJobRow
        holder = (
            row.lease_token.is_(None)
            if expected_token is None
            else row.lease_token == expected_token
        )
        with session_scope() as s:
            found = s.execute(
                update(row)
                .where(
                    row.job_id == job.job_id,
                    row.version == expected_version,
                    holder,
                )
                .values(
                    state=job.state,
                    plan=job.plan,
                    attempts=job.attempts,
                    error_code=job.error_code,
                    error_message=job.error_message,
                    output_path=job.output_path,
                    assembled_pieces=job.assembled_pieces,
                    next_retry_at=_moment(job.next_retry_at),
                    lease_until=_moment(job.lease_until),
                    lease_token=job.lease_token,
                    correlation_id=job.correlation_id,
                    started_at=_moment(job.started_at),
                    finished_at=_moment(job.finished_at),
                    version=expected_version + 1,
                    updated_at=func.now(),
                )
                .returning(row.job_id),
            )
            return found.scalar_one_or_none() is not None

    def save_piece(self, piece: StoredVideoPiece, lease_token: str | None) -> bool:
        job_id = piece.job_id
        job = VideoJobRow
        row = VideoPieceRow
        with session_scope() as s:
            holder = s.execute(
                select(job.lease_token).where(job.job_id == job_id).with_for_update(),
            ).one_or_none()
            if holder is None or holder.lease_token != lease_token:
                return False
            written = {
                "state": piece.state,
                "attempts": piece.attempts,
                "provider_task_id": piece.provider_task_id,
                "input_path": piece.input_path,
                "output_path": piece.output_path,
                "last_error": piece.last_error,
                "next_retry_at": _moment(piece.next_retry_at),
            }
            s.execute(
                insert(row)
                .values(
                    job_id=job_id,
                    index=piece.index,
                    state=piece.state,
                    attempts=piece.attempts,
                    provider_task_id=piece.provider_task_id,
                    input_path=piece.input_path,
                    output_path=piece.output_path,
                    last_error=piece.last_error,
                    next_retry_at=_moment(piece.next_retry_at),
                )
                .on_conflict_do_update(
                    constraint="uq_video_pieces_job_index",
                    set_=written | {"updated_at": func.now()},
                ),
            )
            return True

    def due(
        self,
        now: float,
        waiting: str,
        active: list[str],
        idle_before: float,
    ) -> list[str]:
        row = VideoJobRow
        moment = _moment(now)
        with session_scope() as s:
            found = s.execute(
                select(row.job_id)
                .where(
                    or_(
                        and_(row.state == waiting, row.next_retry_at <= moment),
                        and_(row.state.in_(active), row.lease_until < moment),
                        and_(
                            row.state.in_(active),
                            row.lease_until.is_(None),
                            row.updated_at < _moment(idle_before),
                        ),
                    ),
                )
                .order_by(row.updated_at),
            ).scalars()
            return list(found)
