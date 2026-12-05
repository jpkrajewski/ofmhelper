# Copyright (C) 2026 jpkrajewski

import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import quote
lazy from collections.abc import Sequence

from pydantic import BaseModel, ConfigDict

from ofmhelpers.config import settings
from ofmhelpers.db.drive_folders.models import UploadTarget
from ofmhelpers.db.drive_uploads import store as upload_store
from ofmhelpers.db.jobs.store import ParamHistory, Readers, get_job
from ofmhelpers.features.account.keys import Keys
from ofmhelpers.features.assets.cards import job_assets
from ofmhelpers.features.assets.manifests import build_ordered_paths, keep_files
from ofmhelpers.features.assets.store import strip_asset_hash_prefix
from ofmhelpers.features.clone.constants import clone_constants
from ofmhelpers.features.clone.export import export_choice
from ofmhelpers.features.clone.run import run_clone
from ofmhelpers.features.clone_pricing.loaders import clone_targets
from ofmhelpers.features.clone_pricing.pricing import clip_duration
from ofmhelpers.features.clone_pricing.targets import CloneTarget, CloneValues
from ofmhelpers.features.jobs.models import CloneCard
from ofmhelpers.features.jobs.runner import start_job
from ofmhelpers.features.jobs.schema import CloneSource
from ofmhelpers.features.kinds import FileKind
from ofmhelpers.features.refusals import CloneRefusedError
from ofmhelpers.integrations.ai_providers.errors import InvalidInputError
from ofmhelpers.integrations.ai_providers.registry import ProviderFactory
from ofmhelpers.media.exports import exports
from ofmhelpers.media.video_probe import duration_s
from ofmhelpers.monitoring.telemetry import in_this_trace
lazy from ofmhelpers.db.drive_folders.schema import DriveUpload
lazy from ofmhelpers.db.jobs.schema import Job
lazy from ofmhelpers.features.assets.models import MediaUpload
lazy from ofmhelpers.features.clone.models import CloneForm
lazy from ofmhelpers.features.storage.service import StorageServiceUploads

TASK = "clone"
PREFIX = "/clone"
FILES_PREFIX = f"{PREFIX}/files"
SUBJECT_TASKS = {TASK, "clone_links"}


class RunChoices(BaseModel):
    provider: str
    target: CloneTarget
    api_key: str
    export: str
    resolution: str


class CloneRun(BaseModel):
    provider: str
    model: str
    prompt: str
    resolution: str
    audio: bool
    export: str
    mirror: bool
    reference_images: list[str]
    duration: int
    reference_videos: list[str]


class DrivePicker(BaseModel):
    drive_targets: list[UploadTarget]
    drive_ready: bool


def _shown_name(path: str) -> str:
    return Path(path).name.split("__", 1)[-1]


def check_choices(
    provider: str,
    api_key: str,
    export: str,
    resolution: str,
    owner: int,
) -> RunChoices:
    provider = provider or settings.aigen.default_provider
    target = clone_targets().get(provider)
    if target is None:
        msg = "That provider cannot clone"
        raise CloneRefusedError(msg)
    api_key = Keys.of(owner).for_run(provider, target.model, api_key)
    if not api_key and ProviderFactory().provider_class(provider).needs_key:
        msg = "API key is required"
        raise CloneRefusedError(msg)
    export = export or settings.exports.default
    if export not in exports():
        msg = "Unknown export"
        raise CloneRefusedError(msg)
    if resolution.upper() not in target.resolutions:
        msg = "Unknown resolution"
        raise CloneRefusedError(msg)
    return RunChoices(
        provider=provider,
        target=target,
        api_key=api_key,
        export=export,
        resolution=resolution.upper(),
    )


def video_seconds(path: str) -> float:
    try:
        return duration_s(Path(path), settings.web.ffmpeg_timeout_s)
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
        msg = f"Could not read the length of {_shown_name(path)}"
        raise CloneRefusedError(msg) from exc


def require_kind(paths: list[str], kind: FileKind, label: str) -> None:
    if any(FileKind.from_ext(p) != kind for p in paths):
        msg = f"{label} must be {kind} files"
        raise CloneRefusedError(msg)


def _require_counts(images: list[str], videos: list[str]) -> None:
    max_images = settings.web.clone_max_images
    if not 1 <= len(images) <= max_images:
        msg = f"Pick between 1 and {max_images} subject images"
        raise CloneRefusedError(msg)
    max_videos = settings.web.clone_max_videos
    if not 1 <= len(videos) <= max_videos:
        msg = f"Pick between 1 and {max_videos} videos"
        raise CloneRefusedError(msg)


def _require_max_length(paths: list[str], seconds: list[float], limit: int) -> None:
    for path, length in zip(paths, seconds, strict=True):
        if length > limit:
            msg = (
                f"{_shown_name(path)} is {length:.1f} s; "
                f"Wan 3.0 takes at most {limit} s"
            )
            raise CloneRefusedError(msg)


class RunPlan(BaseModel):
    model_config = ConfigDict(frozen=True)
    prompt: str
    audio: bool
    mirror: bool
    images: list[str]
    videos: list[str]
    seconds: list[float]


def require_media(images: list[str], videos: list[str]) -> None:
    _require_counts(images, videos)
    require_kind(images, FileKind.IMAGE, "The subject")
    require_kind(videos, FileKind.VIDEO, "Videos")


def plan_runs(choices: RunChoices, plan: RunPlan) -> list[CloneRun]:
    target = choices.target
    _require_max_length(plan.videos, plan.seconds, target.max_reference_s)
    durations: list[int] = []
    for length in plan.seconds:
        durations.append(clip_duration(target.spec, length))
    runs: list[CloneRun] = []
    try:
        for video, duration in zip(plan.videos, durations, strict=True):
            target.spec.check(
                CloneValues(
                    target=target,
                    prompt=plan.prompt,
                    resolution=choices.resolution,
                    duration=duration,
                    audio=plan.audio,
                    images=plan.images,
                    video=video,
                ).model_dump(),
            )
            runs.append(
                CloneRun(
                    provider=choices.provider,
                    model=target.model,
                    prompt=plan.prompt,
                    resolution=choices.resolution,
                    audio=plan.audio,
                    export=choices.export,
                    mirror=plan.mirror,
                    reference_images=plan.images,
                    duration=duration,
                    reference_videos=[video],
                ),
            )
    except InvalidInputError as exc:
        raise CloneRefusedError(str(exc)) from None
    return runs


class Submit(BaseModel):
    model_config = ConfigDict(frozen=True)

    actor: str
    owner: int
    assets_root: Path

    def _picked(self, manifest: str, files: Sequence[MediaUpload]) -> list[str]:
        return build_ordered_paths(
            manifest,
            files,
            self.assets_root,
            user_id=self.owner,
        )

    def _queue(self, run: CloneRun, api_key: str) -> str:
        params = run.model_dump()
        return start_job(
            TASK,
            params,
            run_clone,
            {"api_key": api_key, "assets_root": str(self.assets_root), **params},
            actor=self.actor,
        )

    def start(self, form: CloneForm) -> list[str]:
        submitted = form.submitted
        choices = check_choices(
            form.paid_form.provider,
            form.paid_form.api_key,
            submitted.export,
            submitted.resolution,
            self.owner,
        )
        images = self._picked(submitted.image_manifest, submitted.image)
        videos = self._picked(submitted.videos_manifest, submitted.videos)
        require_media(images, videos)
        plan = RunPlan(
            prompt=submitted.prompt,
            audio=submitted.audio,
            mirror=submitted.mirror,
            images=images,
            videos=videos,
            seconds=self._seconds(videos),
        )
        job_ids: list[str] = []
        for run in plan_runs(choices, plan):
            job_ids.append(self._queue(run, choices.api_key))
        return job_ids

    def _seconds(self, videos: list[str]) -> list[float]:
        with ThreadPoolExecutor(settings.web.clone_probe_workers) as pool:
            return list(pool.map(in_this_trace(video_seconds), videos))


def export_label(job: Job) -> str:
    name = export_choice(
        job.params.get("export"),
        capcut=bool(job.params.get("capcut")),
    )
    choice = exports().get(name)
    return choice.label if choice else name


def source(job: Job) -> CloneSource | None:
    videos = job.params.get("reference_videos") or []
    if not videos:
        return None
    path = Path(str(videos[0]))
    name = strip_asset_hash_prefix(path.name)
    if name == path.name or not path.is_file():
        return None
    size = clone_constants().source_thumb_px
    thumb = f"/refs/thumb?path={quote(str(path), safe='')}&size={size}"
    return CloneSource(name=name, thumb_url=thumb)


def card(job: Job, uploads: list[DriveUpload]) -> CloneCard:
    found = job_assets(job, FILES_PREFIX)
    return CloneCard.from_job(
        job,
        found.assets,
        found.failed_sources,
        {
            "task_label": export_label(job),
            "poll_prefix": PREFIX,
            "result_kind": "video",
            "drive_uploads": uploads,
            "source": source(job),
        },
    )


def cards(jobs: list[Job]) -> list[CloneCard]:
    uploads: dict[str, list[DriveUpload]] = {}
    items = []
    for job in jobs:
        items.append(job.id)
    for upload in upload_store.for_jobs(items):
        uploads.setdefault(upload.job_id, []).append(upload)
    cards_2: list[CloneCard] = []
    for each_j in jobs:
        cards_2.append(card(each_j, uploads.get(each_j.id, [])))
    return cards_2


def cards_of(job_ids: list[str], actor: str) -> list[CloneCard]:
    return cards(
        [job for j in reversed(job_ids) if (job := get_job(j, actor)) is not None],
    )


def drive_picker(uploads: StorageServiceUploads) -> DrivePicker:
    found = uploads.targets()
    return DrivePicker(
        drive_targets=sorted(
            found,
            key=lambda found_item: (
                found_item.waiting is None,
                found_item.waiting or 0,
                -(found_item.followers or 0),
            ),
        ),
        drive_ready=uploads.connected(),
    )


class SubjectPicks(BaseModel):
    last_used: list[str]
    most_used: list[str]


def subject_picks(actor: str | frozenset[str], assets_root: Path) -> SubjectPicks:
    web = settings.web
    subjects = ParamHistory(
        tasks=frozenset(SUBJECT_TASKS),
        actor=actor,
        field="reference_images",
    )
    return SubjectPicks(
        last_used=_stored(
            subjects.last_used_firsts(web.clone_last_subjects * 3),
            assets_root,
            web.clone_last_subjects,
        ),
        most_used=_stored(
            subjects.most_used_firsts(web.clone_top_subjects * 3),
            assets_root,
            web.clone_top_subjects,
        ),
    )


def _digest(path: str) -> str:
    return Path(path).name.split("__", 1)[0]


def _stored(candidates: list[str], assets_root: Path, limit: int) -> list[str]:
    found: list[str] = []
    for path in candidates:
        if len(found) == limit:
            break
        if copy := _stored_copy(path, assets_root):
            found.append(copy)
    return found


def _stored_copy(path: str, assets_root: Path) -> str | None:
    if kept := keep_files(
        [path, str(assets_root / Path(path).name)],
        assets_root,
        FileKind.IMAGE,
    ):
        return kept[0]
    digest = _digest(path)
    if not clone_constants().sha256.fullmatch(digest):
        return None
    others = sorted(str(p) for p in assets_root.glob(f"{digest}__*"))
    return next(iter(keep_files(others, assets_root, FileKind.IMAGE)), None)


def upload_states(
    job_ids: list[str],
    actors: Readers,
    team: frozenset[int],
) -> list[DriveUpload]:
    items = []
    for job_id in job_ids:
        if get_job(job_id, actors) is not None:
            items.append(job_id)
    return upload_store.for_jobs(
        items,
        team,
    )
