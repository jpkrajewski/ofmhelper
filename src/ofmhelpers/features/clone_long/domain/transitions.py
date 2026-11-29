# Copyright (C) 2026 jpkrajewski

from functools import lru_cache

from pydantic import BaseModel, ConfigDict

from ofmhelpers.features.clone_long.domain.enums import JobState, PieceState
from ofmhelpers.features.clone_long.domain.exceptions import TransitionError


class Transitions(BaseModel):
    model_config = ConfigDict(frozen=True)

    job: dict[JobState, frozenset[JobState]]
    piece: dict[PieceState, frozenset[PieceState]]

    def check_job(self, before: JobState, after: JobState) -> None:
        if after not in self.job[before]:
            msg = f"a long clone cannot go from {before} to {after}"
            raise TransitionError(msg)

    def check_piece(self, before: PieceState, after: PieceState) -> None:
        if after not in self.piece[before]:
            msg = f"a piece cannot go from {before} to {after}"
            raise TransitionError(msg)


@lru_cache(maxsize=1)
def transitions() -> Transitions:
    job = JobState
    piece = PieceState
    stopped = frozenset({job.FAILED, job.CANCELLED})
    return Transitions(
        job={
            job.PENDING: frozenset({job.VALIDATING}) | stopped,
            job.VALIDATING: frozenset({job.PLANNING}) | stopped,
            job.PLANNING: frozenset({job.GENERATING}) | stopped,
            job.GENERATING: frozenset(
                {job.ASSEMBLING, job.RETRY_WAIT, job.REFUSED, job.AWAITING_CONTINUE},
            )
            | stopped,
            job.ASSEMBLING: frozenset(
                {
                    job.AWAITING_CONTINUE,
                    job.REGISTERING,
                    job.RETRY_WAIT,
                    job.GENERATING,
                },
            )
            | stopped,
            job.AWAITING_CONTINUE: frozenset({job.GENERATING, job.CANCELLED}),
            job.REGISTERING: frozenset(
                {job.SUCCEEDED, job.RETRY_WAIT, job.FAILED},
            ),
            job.RETRY_WAIT: frozenset(
                {job.GENERATING, job.ASSEMBLING, job.REGISTERING},
            )
            | stopped,
            job.FAILED: frozenset(
                {job.PENDING, job.GENERATING, job.ASSEMBLING, job.REGISTERING},
            ),
            job.REFUSED: frozenset({job.GENERATING, job.CANCELLED}),
            job.SUCCEEDED: frozenset({job.GENERATING}),
            job.CANCELLED: frozenset(),
        },
        piece={
            piece.PENDING: frozenset({piece.CUTTING, piece.CANCELLED}),
            piece.CUTTING: frozenset(
                {piece.SUBMITTING, piece.RETRY_WAIT, piece.FAILED, piece.CANCELLED},
            ),
            piece.SUBMITTING: frozenset(
                {piece.GENERATING, piece.RETRY_WAIT, piece.FAILED, piece.REFUSED},
            ),
            piece.GENERATING: frozenset(
                {piece.DOWNLOADING, piece.RETRY_WAIT, piece.FAILED, piece.REFUSED},
            ),
            piece.DOWNLOADING: frozenset(
                {piece.SUCCEEDED, piece.RETRY_WAIT, piece.FAILED},
            ),
            piece.RETRY_WAIT: frozenset(
                {piece.PENDING, piece.SUBMITTING, piece.GENERATING, piece.CANCELLED},
            ),
            piece.FAILED: frozenset({piece.PENDING, piece.GENERATING}),
            piece.REFUSED: frozenset({piece.PENDING}),
            piece.SUCCEEDED: frozenset({piece.PENDING, piece.DOWNLOADING}),
            piece.CANCELLED: frozenset(),
        },
    )
