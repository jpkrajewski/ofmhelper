# Copyright (C) 2026 jpkrajewski

import logging
import time
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from ofmhelpers.config import settings
from ofmhelpers.db.jobs.store import Readers, get_job
from ofmhelpers.features.assets.cards import result_assets
from ofmhelpers.features.assets.manifests import keep_videos
from ofmhelpers.features.clone_long.application.workflow import resume_state
from ofmhelpers.features.clone_long.constants import CloneLongTask, clone_long_constants
from ofmhelpers.features.clone_long.domain.enums import JobState
from ofmhelpers.features.clone_long.domain.planner import VideoPlanner
from ofmhelpers.features.clone_long.errors import PlanningError
from ofmhelpers.features.clone_long.infrastructure.ffmpeg import VideoTools
from ofmhelpers.features.clone_long.infrastructure.provider_gateway import (
    WanGenerationGateway,
    long_clone_resolutions,
    long_clone_target,
    long_clone_targets,
)
from ofmhelpers.features.clone_long.infrastructure.repository import (
    SqlWorkflowRepository,
)
from ofmhelpers.features.clone_long.infrastructure.workspace import Workspace
from ofmhelpers.features.clone_long.pricing import rate
from ofmhelpers.features.clone_pricing.errors import UnpricedError
from ofmhelpers.features.generate.choices import provider_choices
from ofmhelpers.features.generate.constants import generate_constants
from ofmhelpers.features.generate.providers import start_provider
from ofmhelpers.features.jobs.models import AssetCard, TaskCard
from ofmhelpers.features.jobs.schema import error_reason
from ofmhelpers.features.kinds import FileKind
from ofmhelpers.features.refusals import NotFoundError
from ofmhelpers.integrations.ai_providers.registry import ProviderFactory
from ofmhelpers.integrations.ai_providers.schema import ProviderChoice
lazy from ofmhelpers.db.documents.jobs import JobStatus
lazy from ofmhelpers.db.jobs.schema import Job
lazy from ofmhelpers.features.clone_long.domain.models import (
    JobRecord,
    PieceRecord,
    VideoPlan,
)

logger = logging.getLogger(__name__)


class FormView(BaseModel):
    prefill_video: list[str]
    providers: list[ProviderChoice]
    selected_provider: str
    rates: dict[str, dict[str, Any]]
    max_video_s: int
    resolutions: list[str]
    default_resolution: str
    default_prompt: str


class CardAction(BaseModel):
    model_config = ConfigDict(frozen=True)

    label: str
    index: int
    regenerate: int | None = None


class LongCloneCard(TaskCard):
    progress: str | None = None
    actions: list[CardAction] = Field(default_factory=list)


def form_view(actor: str, assets_root: Path, videos: list[str]) -> FormView:
    targets = long_clone_targets()
    names: list[str] = []
    rates: dict[str, dict[str, Any]] = {}
    for name, target in targets.items():
        names.append(name)
        offered = rate(name).model_dump()
        offered["max_piece_s"] = target.max_reference_s
        rates[name] = offered
    return FormView(
        prefill_video=keep_videos(videos, assets_root)[:1],
        providers=provider_choices(names),
        selected_provider=start_provider(
            actor,
            generate_constants().clone_tasks,
            names,
        ),
        rates=rates,
        max_video_s=settings.clone_long.max_video_s,
        resolutions=long_clone_resolutions(),
        default_resolution=clone_long_constants().default_resolution,
        default_prompt=settings.web.clone_default_prompt,
    )


def _label(job: Job) -> str:
    usd = job.params.get("usd")
    pieces = job.params.get("pieces")
    if usd is None:
        return clone_long_constants().label
    noun = "piece" if pieces == 1 else "pieces"
    return f"{clone_long_constants().target_label} · {pieces} {noun} · ${usd:.2f}"


def _progress(job: Job, workflow: JobRecord) -> str | None:
    texts = clone_long_constants()
    plan = workflow.plan
    if plan is None:
        return None
    done = workflow.succeeded_pieces
    paid = float(job.cost_usd or 0)
    following = workflow.next_piece
    if workflow.state == JobState.AWAITING_CONTINUE:
        seconds = 0.0
        for piece in done:
            seconds += plan.pieces[piece.index].duration
        return texts.paused.format(
            done=len(done),
            count=plan.count,
            seconds=seconds,
            paid=paid,
        )
    if workflow.state == JobState.RETRY_WAIT:
        return _retrying(workflow, plan.count)
    if (workflow.state.stopped or stuck(job, workflow)) and following is not None:
        how = (
            texts.refused_word
            if workflow.state == JobState.REFUSED
            else texts.failed_word
        )
        return texts.stopped.format(
            number=following.index + 1,
            count=plan.count,
            how=how,
            done=len(done),
            paid=paid,
        )
    if workflow.state.runnable and following is not None:
        return texts.generating.format(number=following.index + 1, count=plan.count)
    return None


def _retrying(workflow: JobRecord, count: int) -> str:
    texts = clone_long_constants()
    reason = error_reason(workflow.error_message)
    following = workflow.next_piece
    if following is None or resume_state(workflow) != JobState.GENERATING:
        return texts.retrying_join.format(reason=reason)
    return texts.retrying_piece.format(
        number=following.index + 1,
        count=count,
        reason=reason,
    )


def stuck(job: Job, workflow: JobRecord) -> bool:
    state = workflow.state
    held = workflow.lease_until is not None and workflow.lease_until > time.time()
    return (
        job.status == JobStatus.FAILED
        and state.runnable
        and state != JobState.RETRY_WAIT
        and not held
    )


def _retries(job: Job, workflow: JobRecord) -> bool:
    return workflow.state.stopped or stuck(job, workflow)


def waits_for_you(job: Job, workflow: JobRecord) -> bool:
    return _retries(job, workflow) or workflow.state in (
        JobState.AWAITING_CONTINUE,
        JobState.RETRY_WAIT,
    )


def workspace_of(workflow: JobRecord) -> Workspace:
    return Workspace(workflow.id, VideoTools(settings.web.ffmpeg_timeout_s))


def card_actions(job: Job, workflow: JobRecord) -> list[CardAction]:
    if workflow.request.provider not in long_clone_targets():
        return []
    if workflow.state == JobState.SUCCEEDED:
        return _finished(workflow)
    return _waiting(job, workflow)


def _finished(workflow: JobRecord) -> list[CardAction]:
    plan = workflow.plan
    made = workflow.succeeded_pieces
    if plan is None or not made or not workspace_of(workflow).exists():
        return []
    return [_regenerate(plan, made[-1])]


def _waiting(job: Job, workflow: JobRecord) -> list[CardAction]:
    if not waits_for_you(job, workflow):
        return []
    plan = workflow.plan
    if plan is None:
        return [_first_try(workflow)] if _retries(job, workflow) else []
    if not workspace_of(workflow).exists():
        return []
    following = workflow.next_piece
    if workflow.state == JobState.AWAITING_CONTINUE and following is not None:
        return _paused(workflow, plan, following)
    return [_retried(workflow, plan)]


def _paused(
    workflow: JobRecord,
    plan: VideoPlan,
    following: PieceRecord,
) -> list[CardAction]:
    texts = clone_long_constants()
    usd = plan.usd_of(plan.pieces[following.index])
    actions = [
        CardAction(label=texts.continue_label.format(usd=usd), index=following.index),
    ]
    made = workflow.succeeded_pieces
    if made:
        actions.append(_regenerate(plan, made[-1]))
    return actions


def _regenerate(plan: VideoPlan, last: PieceRecord) -> CardAction:
    usd = plan.usd_of(plan.pieces[last.index])
    return CardAction(
        label=clone_long_constants().regenerate_label.format(usd=usd),
        index=last.index,
        regenerate=last.attempts,
    )


def _retried(workflow: JobRecord, plan: VideoPlan) -> CardAction:
    texts = clone_long_constants()
    priced, free = (
        (texts.retry_now_label, texts.retry_now_free_label)
        if workflow.state == JobState.RETRY_WAIT
        else (texts.retry_label, texts.retry_free_label)
    )
    maybe_made = workflow.error_code == texts.maybe_made_code
    if maybe_made and workflow.state == JobState.FAILED:
        priced = texts.retry_maybe_billed_label
    following = workflow.next_piece
    if following is None:
        return CardAction(label=free, index=len(workflow.pieces))
    paid = (
        resume_state(workflow) == JobState.GENERATING
        and following.provider_task_id is None
    )
    usd = plan.usd_of(plan.pieces[following.index])
    return CardAction(
        label=priced.format(usd=usd) if paid else free,
        index=following.index,
    )


def _first_try(workflow: JobRecord) -> CardAction:
    texts = clone_long_constants()
    request = workflow.request
    try:
        plan = planner_for(request.provider, "").plan(request)
    except PlanningError, UnpricedError:
        logger.debug(
            "clone-long %s cannot be planned: its Retry stops before any paid call",
            workflow.id,
            exc_info=True,
        )
        return CardAction(label=texts.retry_free_label, index=0)
    usd = plan.usd_of(plan.pieces[0])
    return CardAction(label=texts.retry_label.format(usd=usd), index=0)


def planner_for(provider: str, api_key: str) -> VideoPlanner:
    gateway = WanGenerationGateway(
        ProviderFactory().create(provider, api_key),
        long_clone_target(provider),
        "",
    )
    return VideoPlanner(gateway.capabilities(), rate(provider))


def card(job: Job, workflow: JobRecord | None = None) -> LongCloneCard:
    assets = result_assets(job, clone_long_constants().files_prefix)
    extra: dict[str, Any] = {
        "task_label": _label(job),
        "poll_prefix": clone_long_constants().prefix,
        "result_kind": FileKind.VIDEO.value,
    }
    if workflow is not None:
        extra["progress"] = _progress(job, workflow)
        extra["actions"] = card_actions(job, workflow)
        stamp = _joined_at(workflow)
        for asset in assets:
            _version(asset, stamp)
    return LongCloneCard.from_job(job, assets, [], extra)


def _joined_at(workflow: JobRecord) -> int:
    if workflow.output_path is None:
        return 0
    try:
        return Path(workflow.output_path).stat().st_mtime_ns
    except FileNotFoundError:  # silent: no joined video: shown unversioned
        return 0


def _versioned(url: str, stamp: int) -> str:
    joiner = "&" if "?" in url else "?"
    return f"{url}{joiner}v={stamp}"


def _version(asset: AssetCard, stamp: int) -> None:
    asset.view_url = _versioned(asset.view_url, stamp)
    asset.download_url = _versioned(asset.download_url, stamp)
    if asset.local_fallback_url is not None:
        asset.local_fallback_url = _versioned(asset.local_fallback_url, stamp)
    if asset.preview_url is not None:
        asset.preview_url = _versioned(asset.preview_url, stamp)
    if asset.poster_url is not None:
        asset.poster_url = _versioned(asset.poster_url, stamp)


def card_of(job_id: str, readers: Readers) -> LongCloneCard:
    job = get_job(job_id, readers)
    if job is None or job.task != CloneLongTask.RUN:
        raise NotFoundError(clone_long_constants().missing)
    return card(job, SqlWorkflowRepository().get(job_id))


def cards(jobs: list[Job]) -> list[LongCloneCard]:
    ids: list[str] = []
    for job in jobs:
        job_id = job.id
        ids.append(job_id)
    workflows: dict[str, JobRecord] = {}
    for workflow in SqlWorkflowRepository().for_jobs(ids):
        workflows[workflow.id] = workflow
    made: list[LongCloneCard] = []
    for job in jobs:
        workflow_card = card(job, workflows.get(job.id))
        made.append(workflow_card)
    return made
