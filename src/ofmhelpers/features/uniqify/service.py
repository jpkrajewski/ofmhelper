# Copyright (C) 2026 jpkrajewski

import shutil
import zipfile
from pathlib import Path
lazy from collections.abc import Callable

from pydantic import BaseModel

from ofmhelpers.cache import enqueue
from ofmhelpers.config import settings
from ofmhelpers.db.jobs.schema import Job, ResultFile
from ofmhelpers.db.jobs.store import create_job, list_jobs_page
from ofmhelpers.features.assets.cards import job_assets
from ofmhelpers.features.assets.store import (
    make_job_dir,
    safe_filename,
)
from ofmhelpers.features.jobs.models import JobCard
from ofmhelpers.features.jobs.runner import run_job
from ofmhelpers.features.jobs.schema import JobQueued
from ofmhelpers.features.refusals import RefusedError
from ofmhelpers.media.uniqify import MetadataMode, Strength, generate_variants
lazy from ofmhelpers.features.uniqify.models import UniqifySubmission

TASK = "uniqify"


class FormView(BaseModel):
    gallery: list[JobCard]
    max_copies: int
    max_trim: float
    strengths: list[Strength]
    metadata_modes: list[MetadataMode]


def _card(job: Job, files_prefix: str) -> JobCard:
    found = job_assets(job, files_prefix)
    return JobCard.from_job(job, found.assets, found.failed_sources)


def form_view(actor: str, files_prefix: str) -> FormView:
    recent = list_jobs_page({TASK}, 0, settings.web.gallery_limit, actor).jobs
    gallery_2 = []
    for job in recent:
        gallery_2.append(_card(job, files_prefix))
    return FormView(
        gallery=gallery_2,
        max_copies=settings.web.uniqify_max_copies,
        max_trim=settings.web.uniqify_max_trim_s,
        strengths=list(Strength),
        metadata_modes=list(MetadataMode),
    )


def start(
    form: UniqifySubmission,
    actor: str,
    upload_root: Path,
    run: Callable[..., list[ResultFile]],
) -> JobQueued:
    source = form.file.filename or ""
    stem = Path(safe_filename(form.output_name or source)).stem
    if not stem:
        msg = "Invalid output name"
        raise RefusedError(msg)

    job_dir = make_job_dir(upload_root)
    saved = f"source_{source}"
    with (job_dir / saved).open("wb") as out:
        shutil.copyfileobj(form.file.file, out)

    params = {
        "source": saved,
        "stem": stem,
        "copies": form.copies,
        "strength": form.strength.value,
        "mirror_pct": form.mirror_pct,
        "trim_secs": form.trim_secs,
        "metadata": form.metadata.value,
    }
    job_id = create_job(TASK, {"dir": str(job_dir), **params}, actor=actor)
    enqueue(run_job, (job_id, run, {"job_dir": str(job_dir), **params}))
    return JobQueued(job_id=job_id)


def run_uniqify(  # noqa: PLR0913, PLR0917
    job_dir: str,
    source: str,
    stem: str,
    copies: int,
    strength: str,
    mirror_pct: float,
    trim_secs: float,
    metadata: str,
) -> list[ResultFile]:
    directory = Path(job_dir)
    outputs = generate_variants(
        directory / source,
        directory,
        stem,
        copies,
        Strength(strength),
        mirror_pct,
        trim_secs,
        MetadataMode(metadata),
        settings.web.uniqify_encode_timeout_s,
    )
    archive = _zip_and_remove(outputs, directory / f"{stem}.zip")
    return [ResultFile(name=archive.name, path=str(archive))]


def _zip_and_remove(files: list[Path], dest: Path) -> Path:
    with zipfile.ZipFile(dest, "w", zipfile.ZIP_STORED) as zf:
        for file in files:
            zf.write(file, file.name)
    for file in files:
        file.unlink()
    return dest
