# Copyright (C) 2026 jpkrajewski

from pathlib import Path

from ofmhelpers.features.clone_long.constants import clone_long_constants
from ofmhelpers.features.clone_long.domain.exceptions import PermanentGenerationError
lazy from ofmhelpers.features.clone_long.domain.models import JobRecord, PieceRecord
lazy from ofmhelpers.features.clone_long.infrastructure.workspace import Workspace


class ChainManager:
    def __init__(self, workspace: Workspace) -> None:
        self.workspace = workspace

    def image_for(self, job: JobRecord, piece: PieceRecord) -> str | None:
        if not job.request.chain or piece.index == 0:
            return None
        previous = job.pieces[piece.index - 1]
        if previous.output_path is None:
            number = previous.index + 1
            msg = clone_long_constants().no_chain_frame.format(number=number)
            raise PermanentGenerationError(msg)
        frame = self.workspace.last_frame(Path(previous.output_path), previous.index)
        return str(frame)

    def prompt_for(self, job: JobRecord, chain_image: str | None) -> str:
        if chain_image is None:
            return job.request.prompt
        return job.request.prompt + clone_long_constants().chain_prompt
