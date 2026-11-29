# Copyright (C) 2026 jpkrajewski

import logging
from pathlib import Path

from ofmhelpers.config import settings
from ofmhelpers.features.clone_long.constants import clone_long_constants
from ofmhelpers.features.clone_long.domain.enums import PieceState
from ofmhelpers.features.clone_long.domain.exceptions import (
    AssemblyError,
    GenerationRefusedError,
    GenerationUnavailableError,
    PermanentGenerationError,
)
from ofmhelpers.features.clone_long.infrastructure.provider_gateway import (
    GenerationGateway,
    GenerationRequest,
    GenerationState,
    GenerationStatus,
    GenerationTask,
)
from ofmhelpers.integrations.ai_providers.errors import ProviderNoCreditsError
lazy from ofmhelpers.features.clone_long.application.chain_manager import ChainManager
lazy from ofmhelpers.features.clone_long.domain.models import (
    JobRecord,
    PiecePlan,
    PieceRecord,
)
lazy from ofmhelpers.features.clone_long.domain.retry_policy import RetryDecider
lazy from ofmhelpers.features.clone_long.infrastructure.repository import (
    WorkflowRepository,
)
lazy from ofmhelpers.features.clone_long.infrastructure.workspace import Workspace

logger = logging.getLogger(__name__)


class PieceGenerator:
    def __init__(
        self,
        repository: WorkflowRepository,
        gateway: GenerationGateway,
        workspace: Workspace,
        chain: ChainManager,
        decider: RetryDecider,
    ) -> None:
        self.repository = repository
        self.gateway = gateway
        self.workspace = workspace
        self.chain = chain
        self.decider = decider

    def generate(self, job: JobRecord, piece: PieceRecord) -> None:
        if piece.state in (
            PieceState.RETRY_WAIT,
            PieceState.FAILED,
            PieceState.REFUSED,
        ):
            self.repository.move_piece(job, piece, self._resumed(piece))
        if piece.state == PieceState.PENDING:
            self.repository.move_piece(job, piece, PieceState.CUTTING)
        if piece.state == PieceState.CUTTING:
            self._cut(job, piece)
            piece.attempts = max(piece.attempts, 1)
            self.repository.move_piece(job, piece, PieceState.SUBMITTING)
        if piece.state == PieceState.SUBMITTING:
            self._submit(job, piece)
        if piece.state == PieceState.GENERATING:
            self._poll(job, piece)
        if piece.state == PieceState.DOWNLOADING:
            self._download(job, piece)

    def _resumed(self, piece: PieceRecord) -> PieceState:
        if piece.provider_task_id is not None:
            return PieceState.GENERATING
        if piece.state != PieceState.RETRY_WAIT:
            msg = clone_long_constants().piece_stopped.format(number=piece.index + 1)
            raise PermanentGenerationError(msg)
        if piece.attempts > 0 and self.workspace.cut(piece.index).is_file():
            return PieceState.SUBMITTING
        return PieceState.PENDING

    def _plan_of(self, job: JobRecord, piece: PieceRecord) -> PiecePlan:
        if job.plan is None:
            msg = f"clone-long {job.id} has no plan"
            raise PermanentGenerationError(msg)
        return job.plan.pieces[piece.index]

    def _cut(self, job: JobRecord, piece: PieceRecord) -> None:
        limit = settings.clone_long.piece_max_side
        try:
            cut = self.workspace.make_cut(
                Path(job.request.source_video),
                self._plan_of(job, piece),
                job.request.shape.within(limit),
            )
        except RuntimeError as exc:
            raise AssemblyError(str(exc)) from exc
        piece.input_path = str(cut)

    def _submit(self, job: JobRecord, piece: PieceRecord) -> None:
        sent = self.gateway.recall(piece.slot)
        if sent is None:
            sent = self.gateway.submit(self._request(job, piece), piece.slot)
        piece.provider_task_id = sent.id
        self.repository.move_piece(job, piece, PieceState.GENERATING)

    def _request(self, job: JobRecord, piece: PieceRecord) -> GenerationRequest:
        plan = self._plan_of(job, piece)
        request = job.request
        chain_image = self.chain.image_for(job, piece)
        images = [request.source_image]
        if chain_image is not None:
            images.append(chain_image)
        aspect_ratio = job.plan.aspect_ratio if job.plan is not None else "adaptive"
        generation = GenerationRequest(
            prompt=self.chain.prompt_for(job, chain_image),
            resolution=request.resolution,
            aspect_ratio=aspect_ratio,
            duration=plan.provider_duration,
            audio=request.audio,
            images=images,
            video=piece.input_path or str(self.workspace.cut(piece.index)),
        )
        self.gateway.check(generation)
        return generation

    def _poll(self, job: JobRecord, piece: PieceRecord) -> None:
        task_id = piece.provider_task_id
        if task_id is None:
            self.repository.move_piece(job, piece, PieceState.PENDING)
            return
        self.gateway.track(GenerationTask(id=task_id), piece.slot)
        state = self.gateway.wait(task_id)
        self.gateway.settle(piece.slot, state)
        if state.status == GenerationStatus.SUCCEEDED:
            self.repository.move_piece(job, piece, PieceState.DOWNLOADING)
            return
        self._dead(job, piece, state)

    def _dead(self, job: JobRecord, piece: PieceRecord, state: GenerationState) -> None:
        piece.provider_task_id = None
        piece.last_error = state.error
        self.repository.save_piece(job, piece)
        said = state.error or "no result"
        if state.status == GenerationStatus.REFUSED:
            raise GenerationRefusedError(said)
        if state.unfetched:
            raise GenerationUnavailableError(said)
        if state.no_credits:
            label = job.request.provider
            raise PermanentGenerationError(said) from ProviderNoCreditsError(
                said,
                provider=label,
            )
        raise PermanentGenerationError(said)

    def _download(self, job: JobRecord, piece: PieceRecord) -> None:
        task_id = piece.provider_task_id
        if task_id is None:
            msg = f"piece {piece.index + 1} has no provider task to download"
            raise PermanentGenerationError(msg)
        result = self.gateway.download(task_id, self.workspace.result(piece.index))
        if not self.workspace.playable(str(result)):
            result.unlink(missing_ok=True)
            msg = f"piece {piece.index + 1} downloaded broken"
            raise GenerationUnavailableError(msg)
        piece.output_path = str(result)
        piece.last_error = None
        self.repository.move_piece(job, piece, PieceState.SUCCEEDED)
        logger.info(
            "clone-long %s piece %d saved",
            job.id,
            piece.index,
            extra={
                "job_id": job.id,
                "piece_index": piece.index,
                "provider": job.request.provider,
                "model": job.request.model,
                "attempt": piece.attempts,
            },
        )
