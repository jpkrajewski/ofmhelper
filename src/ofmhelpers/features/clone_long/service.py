# Copyright (C) 2026 jpkrajewski

import logging
import subprocess
import time
from pathlib import Path
from typing import Protocol

from pydantic import BaseModel, ConfigDict

from ofmhelpers.config import settings
from ofmhelpers.db.jobs.store import (
    create_job,
    finish_job,
    get_job,
    record_failure,
    reopen_settled,
)
from ofmhelpers.features.account.keys import Keys
from ofmhelpers.features.assets.manifests import build_ordered_paths
from ofmhelpers.features.clone_long.application.workflow import resume_state
from ofmhelpers.features.clone_long.constants import CloneLongTask, clone_long_constants
from ofmhelpers.features.clone_long.domain.enums import JobState, PieceState
from ofmhelpers.features.clone_long.domain.exceptions import (
    LeaseLostError,
    PlanningError,
    TransitionError,
)
from ofmhelpers.features.clone_long.domain.models import (
    JobRecord,
    PieceRecord,
    Shape,
    VideoRequest,
)
from ofmhelpers.features.clone_long.infrastructure.ffmpeg import VideoTools
from ofmhelpers.features.clone_long.infrastructure.provider_gateway import (
    long_clone_resolutions,
    long_clone_targets,
)
from ofmhelpers.features.clone_long.infrastructure.repository import (
    SqlWorkflowRepository,
)
from ofmhelpers.features.clone_long.jobs.handlers import key_for, queue_step
from ofmhelpers.features.clone_long.page import (
    CardAction,
    card_actions,
    planner_for,
    stuck,
    waits_for_you,
    workspace_of,
)
from ofmhelpers.features.clone_pricing.pricing import UnpricedError
from ofmhelpers.features.kinds import FileKind
from ofmhelpers.features.refusals import (
    ConflictError,
    NotFoundError,
    RefusedError,
    TryAgainError,
)
from ofmhelpers.integrations.ai_providers import tasks
lazy from ofmhelpers.db.jobs.schema import Job, JobStatus
lazy from ofmhelpers.features.assets.models import ImageUpload, VideoUpload

logger = logging.getLogger(__name__)


class Submitted(Protocol):
    provider: str
    api_key: str
    prompt: str
    resolution: str
    image: list[ImageUpload]
    image_manifest: str
    video: list[VideoUpload]
    video_manifest: str


class Measured(BaseModel):
    seconds: float
    shape: Shape


def _one(paths: list[str], kind: FileKind, label: str) -> str:
    if len(paths) != 1 or FileKind.from_ext(paths[0]) != kind:
        msg = f"Pick one {label}"
        raise RefusedError(msg)
    return paths[0]


def _measure(path: str) -> Measured:
    tools = VideoTools(settings.web.ffmpeg_timeout_s)
    try:
        found = Measured(
            seconds=tools.length(Path(path)),
            shape=tools.shape(Path(path)),
        )
    except (
        OSError,
        RuntimeError,
        ValueError,
        KeyError,
        subprocess.SubprocessError,
    ) as exc:
        msg = "Could not read the video's length"
        raise RefusedError(msg) from exc
    longest = settings.clone_long.max_video_s
    if found.seconds > longest:
        msg = f"The video is {found.seconds:.0f} s; the longest is {longest} s"
        raise RefusedError(msg)
    return found


class LongCloneService(BaseModel):
    model_config = ConfigDict(frozen=True)

    actor: str
    owner_id: int
    assets_root: Path

    def start(self, form: Submitted) -> str:
        targets = long_clone_targets()
        if form.provider not in targets:
            msg = "That provider cannot clone"
            raise RefusedError(msg)
        target = targets[form.provider]
        api_key = Keys.of(self.owner_id).for_run(
            form.provider,
            target.model,
            form.api_key,
        )
        if not api_key:
            msg = "API key is required"
            raise RefusedError(msg)
        if form.resolution not in long_clone_resolutions():
            msg = "Unknown resolution"
            raise RefusedError(msg)
        image = _one(
            build_ordered_paths(
                form.image_manifest,
                form.image,
                self.assets_root,
                user_id=self.owner_id,
            ),
            FileKind.IMAGE,
            "subject image",
        )
        video = _one(
            build_ordered_paths(
                form.video_manifest,
                form.video,
                self.assets_root,
                user_id=self.owner_id,
            ),
            FileKind.VIDEO,
            "video",
        )
        measured = _measure(video)
        switches = settings.clone_long
        request = VideoRequest(
            provider=form.provider,
            model=target.model,
            prompt=form.prompt or settings.web.clone_default_prompt,
            source_image=image,
            source_video=video,
            width=measured.shape.width,
            height=measured.shape.height,
            duration=measured.seconds,
            resolution=form.resolution,
            audio=switches.audio,
            chain=switches.chain,
            colour_match=switches.colour_match,
        )
        try:
            plan = planner_for(form.provider, api_key).plan(request)
        except (PlanningError, UnpricedError) as exc:
            raise RefusedError(str(exc)) from exc
        params = request.model_dump()
        params["pieces"] = plan.count
        params["credits"] = plan.estimated_credits
        params["usd"] = plan.estimated_usd
        job_id = create_job(CloneLongTask.RUN, params, actor=self.actor)
        repository = SqlWorkflowRepository()
        try:
            repository.create(job_id, job_id)
        except Exception:
            record_failure(job_id, clone_long_constants().not_started)
            raise
        try:
            queue_step(job_id, api_key, str(self.assets_root))
        except Exception as error:
            _not_started(repository, job_id, error)
            raise
        return job_id

    def proceed(
        self,
        job_id: str,
        index: int,
        regenerate: int | None,
        typed_key: str,
    ) -> str:
        row = get_job(job_id, self.actor)
        repository = SqlWorkflowRepository()
        workflow = repository.get(job_id) if row is not None else None
        if row is None or workflow is None or row.task != CloneLongTask.RUN:
            raise NotFoundError(clone_long_constants().missing)
        _check_waiting(workflow, row, index, regenerate)
        if workflow.lease_token is not None:
            repository.release(workflow)
        after = _next_state(row, workflow)
        api_key = key_for(workflow, self.owner_id, typed_key)
        if not api_key and after.needs_provider_key:
            msg = "API key is required"
            raise RefusedError(msg)
        rerun = _Rerun(repository, workflow, row)
        rerun.reopen(after, regenerate)
        rerun.queue(api_key or "", self.assets_root)
        return job_id


class _Rerun:
    def __init__(
        self,
        repository: SqlWorkflowRepository,
        workflow: JobRecord,
        row: Job,
    ) -> None:
        self.repository = repository
        self.workflow = workflow
        self.row = row
        self.kept = workflow.model_copy(deep=True)
        self.settled = row.status != JobStatus.running
        self.redone: PieceRecord | None = None

    def reopen(self, state: JobState, regenerate: int | None) -> None:
        not_waiting = clone_long_constants().not_waiting
        self.workflow.attempts = 0
        try:
            self.redone = self._redo(regenerate)
            _move(self.repository, self.workflow, state)
        except (TransitionError, LeaseLostError) as exc:
            self.put_back()
            raise ConflictError(not_waiting) from exc
        try:
            reopened = not self.settled or reopen_settled(self.workflow.id)
        except Exception as error:
            self.undo(error)
            raise
        if not reopened:
            self.put_back()
            raise ConflictError(not_waiting)

    def queue(self, api_key: str, assets_root: Path) -> None:
        try:
            if self.redone is not None:
                frame = workspace_of(self.workflow).chain(self.redone.index)
                frame.unlink(missing_ok=True)
            queue_step(self.workflow.id, api_key, str(assets_root))
        except Exception as error:
            self.undo(error)
            raise

    def _redo(self, regenerate: int | None) -> PieceRecord | None:
        if regenerate is None:
            _retry_stopped_piece(self.repository, self.workflow)
            return None
        return _regenerate_last_piece(self.repository, self.workflow)

    def undo(self, error: Exception) -> None:
        logger.warning(
            "clone-long %s: not started again, put back to %s",
            self.kept.id,
            self.kept.state,
            exc_info=error,
        )
        self.put_back()
        if self.settled:
            _settle_again(self.row)

    def put_back(self) -> None:
        kept = self.kept
        kept.version = self.workflow.version
        try:
            self.repository.save(kept)
        except TransitionError as exc:
            logger.warning(
                "clone-long %s: changed by a worker or another tab meanwhile, "
                "its pieces are left as that writer saved them",
                kept.id,
                exc_info=True,
            )
            raise ConflictError(clone_long_constants().not_waiting) from exc
        for before, piece in zip(kept.pieces, self.workflow.pieces, strict=True):
            if before != piece:
                self.repository.save_piece(kept, before)


def _not_started(
    repository: SqlWorkflowRepository,
    job_id: str,
    error: Exception,
) -> None:
    reason = clone_long_constants().not_started
    logger.warning("clone-long %s: %s", job_id, reason, exc_info=error)
    record_failure(job_id, reason)
    workflow = repository.get(job_id)
    if workflow is None:
        return
    workflow.error_code = JobState.FAILED.value
    workflow.error_message = reason
    repository.transition(workflow, JobState.FAILED)


def _move(
    repository: SqlWorkflowRepository,
    workflow: JobRecord,
    state: JobState,
) -> None:
    if workflow.state == state:
        repository.save(workflow)
        return
    repository.transition(workflow, state)


def _next_state(row: Job, workflow: JobRecord) -> JobState:
    if stuck(row, workflow):
        return workflow.state
    if workflow.plan is None:
        return JobState.PENDING
    if workflow.state in (JobState.AWAITING_CONTINUE, JobState.SUCCEEDED):
        return JobState.GENERATING
    return resume_state(workflow)


def _check_waiting(
    workflow: JobRecord,
    row: Job,
    index: int,
    regenerate: int | None,
) -> None:
    texts = clone_long_constants()
    on_pieces = waits_for_you(row, workflow) or workflow.state == JobState.SUCCEEDED
    planned = workflow.plan is not None
    if on_pieces and planned and not workspace_of(workflow).exists():
        raise RefusedError(texts.pieces_cleared)
    if _offered(row, workflow, index, regenerate) is None:
        stale = texts.not_next_piece if regenerate is None else texts.made_again
        raise ConflictError(stale)
    finishing = row.status == JobStatus.running or bool(tasks.of_job(workflow.id))
    if workflow.state != JobState.RETRY_WAIT and finishing:
        raise TryAgainError(texts.still_finishing)
    if workflow.lease_until is not None and workflow.lease_until > time.time():
        raise TryAgainError(texts.still_finishing)


def _offered(
    row: Job,
    workflow: JobRecord,
    index: int,
    regenerate: int | None,
) -> CardAction | None:
    for action in card_actions(row, workflow):
        if action.index == index and action.regenerate == regenerate:
            return action
    return None


def _regenerate_last_piece(
    repository: SqlWorkflowRepository,
    workflow: JobRecord,
) -> PieceRecord:
    last = workflow.succeeded_pieces[-1]
    last.attempts += 1
    last.provider_task_id = None
    last.output_path = None
    last.last_error = None
    repository.move_piece(workflow, last, PieceState.PENDING)
    workflow.assembled_pieces = last.index
    return last


def _retry_stopped_piece(
    repository: SqlWorkflowRepository,
    workflow: JobRecord,
) -> None:
    following = workflow.next_piece
    if (
        following is None
        or following.provider_task_id is not None
        or following.state not in (PieceState.FAILED, PieceState.REFUSED)
    ):
        return
    following.attempts += 1
    repository.move_piece(workflow, following, PieceState.PENDING)


def _settle_again(row: Job) -> None:
    if row.status == JobStatus.done:
        finish_job(row.id, row.result)
        return
    record_failure(row.id, row.error or "")
