# Copyright (C) 2026 jpkrajewski

from pathlib import Path

from pydantic import BaseModel, ConfigDict

from ofmhelpers.features.clone.export import (
    ResultExport,
    export_choice,
    export_results,
)
from ofmhelpers.features.clone_pricing.loaders import clone_targets
from ofmhelpers.features.clone_pricing.targets import CloneValues
from ofmhelpers.features.generate.service import AiCall, generate_ai
from ofmhelpers.media.exports import ExportOptions
lazy from ofmhelpers.db.jobs.schema import ResultFile


def run_clone(  # noqa: PLR0913, PLR0917
    job_id: str,
    api_key: str,
    assets_root: str,
    provider: str,
    prompt: str,
    resolution: str,
    duration: int,
    reference_images: list[str],
    reference_videos: list[str],
    *,
    audio: bool = False,
    export: str | None = None,
    mirror: bool = False,
    capcut: bool = False,
    export_failures: int = 0,
    model: str | None = None,  # noqa: ARG001
    link: str | None = None,  # noqa: ARG001
    batch: str | None = None,  # noqa: ARG001
) -> list[ResultFile]:
    call = CloneCall(
        job_id=job_id,
        api_key=api_key,
        assets_root=assets_root,
        provider=provider,
        prompt=prompt,
        resolution=resolution,
        reference_images=reference_images,
        audio=audio,
        export=export,
        mirror=mirror,
        capcut=capcut,
        export_failures=export_failures,
    )
    return clone_video(call, duration=duration, video=reference_videos[0])


class CloneCall(BaseModel):
    model_config = ConfigDict(frozen=True)
    job_id: str
    api_key: str
    assets_root: str
    provider: str
    prompt: str
    resolution: str
    reference_images: list[str]
    audio: bool = False
    export: str | None = None
    mirror: bool = False
    capcut: bool = False
    export_failures: int = 0


def clone_video(call: CloneCall, *, duration: int, video: str) -> list[ResultFile]:
    target = clone_targets()[call.provider]
    values = CloneValues(
        target=target,
        prompt=call.prompt,
        resolution=call.resolution,
        duration=duration,
        audio=call.audio,
        images=call.reference_images,
        video=video,
    )
    results = generate_ai(
        call.job_id,
        call.api_key,
        call.assets_root,
        AiCall(provider=call.provider, model=target.model, values=values.model_dump()),
    )
    fake = call.provider == "fake"
    return export_results(
        call.job_id,
        results,
        ResultExport(
            export="original"
            if fake
            else export_choice(call.export, capcut=call.capcut),
            options=ExportOptions(mirror=call.mirror),
            assets_root=Path(call.assets_root),
            failures=call.export_failures,
        ),
    )
