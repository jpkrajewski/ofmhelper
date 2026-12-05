# Copyright (C) 2026 jpkrajewski

from pydantic import BaseModel, ConfigDict, Field

from ofmhelpers.db.documents.jobs import JobStatus
from ofmhelpers.db.downloads import store as downloads
from ofmhelpers.features.assets.names import download_name
from ofmhelpers.features.jobs.models import AssetCard
from ofmhelpers.features.jobs.schema import FailedSource, error_reason
from ofmhelpers.features.kinds import FileKind
from ofmhelpers.features.previews import render as previews
lazy from ofmhelpers.db.jobs.schema import Job


class JobAssets(BaseModel):
    assets: list[AssetCard] = Field(default_factory=list)
    failed_sources: list[FailedSource] = Field(default_factory=list)


class AssetFile(BaseModel):
    model_config = ConfigDict(frozen=True)
    name: str
    index: int
    files_prefix: str
    source: str | None = None
    remote_url: str | None = None
    local: bool = True
    job_id: str = ""
    removed: bool = False
    again_error: str | None = None


def asset_card(file: AssetFile) -> AssetCard:
    local_url = f"{file.files_prefix}/{file.index}"
    kind = FileKind.from_ext(file.name)
    if file.removed:
        card = _removed_card(file, local_url)
        if file.again_error is None:
            return card
        card.removed_reason = error_reason(file.again_error)
        card.removed_error = file.again_error
        return card
    previewed = file.local and kind in (FileKind.IMAGE, FileKind.VIDEO)
    preview_url = f"{local_url}/preview" if previewed else None
    if (
        previewed
        and kind == FileKind.VIDEO
        and not previews.preview_path(file.job_id, file.index, kind).is_file()
    ):
        preview_url = local_url
    return AssetCard(
        name=file.name,
        index=file.index,
        kind=kind,
        view_url=file.remote_url or local_url,
        download_url=file.remote_url or f"{local_url}?dl=1",
        download_name=download_name(file.name, file.job_id),
        local_fallback_url=local_url if file.remote_url else None,
        preview_url=preview_url,
        poster_url=f"{local_url}/poster"
        if previewed and kind == FileKind.VIDEO
        else None,
        source=file.source,
    )


def _removed_card(file: AssetFile, local_url: str) -> AssetCard:
    kind = FileKind.from_ext(file.name)
    poster = (
        kind == FileKind.VIDEO
        and previews.poster_path(file.job_id, file.index).is_file()
    )
    preview = (
        kind == FileKind.IMAGE
        and previews.preview_path(file.job_id, file.index, kind).is_file()
    )
    return AssetCard(
        name=file.name,
        index=file.index,
        kind=kind,
        view_url=local_url,
        download_url=f"{local_url}?dl=1",
        download_name=download_name(file.name, file.job_id),
        preview_url=f"{local_url}/preview" if preview else None,
        poster_url=f"{local_url}/poster" if poster else None,
        source=file.source,
        removed=True,
    )


def _removed_positions(job: Job) -> list[int]:
    paths = []
    for r in job.download_results():
        paths.extend(r.output_paths)
    if all(path.is_file() for path in paths):
        return []
    positions: list[int] = []
    for file in downloads.removed_in([job.id]):
        positions.append(file.position)
    return positions


def result_assets(job: Job, files_prefix: str) -> list[AssetCard]:
    prefix = f"{files_prefix}/{job.id}"
    assets: list[AssetCard] = []
    for index, result in enumerate(job.result_files()):
        assets.append(
            asset_card(
                AssetFile(
                    name=result.name,
                    index=index,
                    files_prefix=prefix,
                    remote_url=result.remote_url,
                    local=result.path is not None,
                    job_id=job.id,
                ),
            ),
        )
    return assets


def job_assets(job: Job, files_prefix: str) -> JobAssets:
    if job.status is not JobStatus.DONE:
        return JobAssets()
    if not job.is_grouped:
        return JobAssets(assets=result_assets(job, files_prefix))

    prefix = f"{files_prefix}/{job.id}"
    assets: list[AssetCard] = []
    failed_sources: list[FailedSource] = []
    removed = _removed_positions(job)
    for download in job.download_results():
        if not download.success:
            failed_sources.append(
                FailedSource(source=download.url, error=download.error or ""),
            )
            continue
        for path in download.output_paths:
            assets.append(
                asset_card(
                    AssetFile(
                        name=path.name,
                        index=len(assets),
                        files_prefix=prefix,
                        source=download.url,
                        job_id=job.id,
                        removed=len(assets) in removed,
                        again_error=download.again_error,
                    ),
                ),
            )
    return JobAssets(assets=assets, failed_sources=failed_sources)
