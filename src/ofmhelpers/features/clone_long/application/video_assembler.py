# Copyright (C) 2026 jpkrajewski

import subprocess
from pathlib import Path

from ofmhelpers.features.clone_long.domain.exceptions import (
    AssemblyError,
    AssemblyTimeoutError,
)
from ofmhelpers.features.kinds import FileKind
from ofmhelpers.features.previews.render import drop_previews
lazy from ofmhelpers.features.clone_long.domain.models import JobRecord, PieceRecord
lazy from ofmhelpers.features.clone_long.domain.retry_policy import RetryDecider
lazy from ofmhelpers.features.clone_long.infrastructure.workspace import Workspace


class VideoAssembler:
    def __init__(self, workspace: Workspace, decider: RetryDecider) -> None:
        self.workspace = workspace
        self.decider = decider

    def broken(self, job: JobRecord) -> list[PieceRecord]:
        found: list[PieceRecord] = []
        for piece in job.succeeded_pieces:
            playable = self.workspace.playable(piece.output_path)
            if not playable:
                found.append(piece)
        return found

    def assemble(self, job: JobRecord) -> Path:
        parts: list[Path] = []
        for piece in job.succeeded_pieces:
            if piece.output_path is not None:
                part = Path(piece.output_path)
                parts.append(part)
        output = self.workspace.output()
        tools = self.workspace.tools
        try:
            tools.join(parts, output, job.request.shape, self.workspace.folder)
        except RuntimeError as exc:
            if isinstance(exc.__cause__, subprocess.TimeoutExpired):
                raise AssemblyTimeoutError(str(exc)) from exc
            raise AssemblyError(str(exc)) from exc
        drop_previews(job.id, 0, FileKind.VIDEO)
        job.output_path = str(output)
        job.assembled_pieces = len(parts)
        return output
