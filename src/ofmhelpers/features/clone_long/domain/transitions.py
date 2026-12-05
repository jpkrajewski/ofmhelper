# Copyright (C) 2026 jpkrajewski

from pydantic import BaseModel, ConfigDict

from ofmhelpers.features.clone_long.domain.enums import JobState, PieceState
from ofmhelpers.features.clone_long.errors import TransitionError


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
