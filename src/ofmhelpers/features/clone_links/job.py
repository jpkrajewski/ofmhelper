# Copyright (C) 2026 jpkrajewski

from ofmhelpers.features.clone_links import run as clone_link_run
from ofmhelpers.features.clone_links.run import CloneLinkRun
lazy from ofmhelpers.db.jobs.schema import ResultFile


def run_clone_link(  # noqa: PLR0913, PLR0917
    job_id: str,
    api_key: str,
    assets_root: str,
    link: str,
    provider: str,
    prompt: str,
    resolution: str,
    reference_images: list[str],
    *,
    audio: bool = False,
    export: str | None = None,
    mirror: bool = False,
    capcut: bool = False,
    model: str | None = None,
    batch: str | None = None,
    source_video: str | None = None,
    source_seconds: float | None = None,
    export_failures: int = 0,
    reference_videos: list[str] | None = None,
    duration: int | None = None,
) -> list[ResultFile]:
    del reference_videos, duration
    return clone_link_run.run_clone_link(
        CloneLinkRun(
            job_id=job_id,
            api_key=api_key,
            assets_root=assets_root,
            link=link,
            provider=provider,
            prompt=prompt,
            resolution=resolution,
            reference_images=reference_images,
            audio=audio,
            export=export,
            mirror=mirror,
            capcut=capcut,
            model=model,
            batch=batch,
            source_video=source_video,
            source_seconds=source_seconds,
            export_failures=export_failures,
        ),
    )
