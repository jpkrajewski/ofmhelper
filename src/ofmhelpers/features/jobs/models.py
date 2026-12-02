# Copyright (C) 2026 jpkrajewski

import json
from typing import Any, Self, override

from pydantic import BaseModel, Field, computed_field

from ofmhelpers.db.clone_ai_checks.schema import CloneFromLink, ReviewReason
from ofmhelpers.db.documents.jobs import JobPreview
from ofmhelpers.db.drive_folders.schema import DriveUpload
from ofmhelpers.db.jobs.schema import JobStatus
from ofmhelpers.features.jobs.schema import (
    CloneSource,
    ErrorText,
    FailedSource,
    InputSetting,
    error_line,
    error_reason,
    error_text,
)
from ofmhelpers.features.kinds import FileKind
lazy from ofmhelpers.db.jobs.schema import Job


class AssetCard(BaseModel):
    name: str
    index: int
    kind: FileKind
    view_url: str
    download_url: str
    download_name: str
    local_fallback_url: str | None = None
    preview_url: str | None = None
    poster_url: str | None = None
    source: str | None = None
    removed: bool = False
    removed_reason: str | None = None
    removed_error: str | None = None


class ReferenceAsset(BaseModel):
    name: str
    kind: FileKind
    view_url: str


class InputFileGroup(BaseModel):
    label: str
    assets: list[ReferenceAsset]


class JobInputs(BaseModel):
    settings: list[InputSetting]
    long_text: list[InputSetting]
    file_groups: list[InputFileGroup]


class JobStatusPayload(BaseModel):
    job_id: str
    task: str
    params: dict[str, Any]
    status: str
    error: str | None
    result: list[AssetCard]
    failed_sources: list[FailedSource]
    preview: JobPreview | None = None
    stage: str | None = None

    @computed_field  # type: ignore[prop-decorator]
    @property
    def error_reason(self) -> str:
        return error_reason(self.error)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def error_line(self) -> str:
        return error_line(self.error)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def error_text(self) -> ErrorText:
        return error_text(self.error)


class JobCard(BaseModel):
    job_id: str
    task: str
    status: JobStatus
    error: str | None
    created_at: float
    params: dict[str, Any]
    assets: list[AssetCard]
    failed_sources: list[FailedSource] = Field(default_factory=list)
    hidden: bool = False
    made_by: str | None = None

    @computed_field  # type: ignore[prop-decorator]
    @property
    def params_json(self) -> str:
        return json.dumps(self.params)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def error_reason(self) -> str:
        return error_reason(self.error)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def error_line(self) -> str:
        return error_line(self.error)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def error_text(self) -> ErrorText:
        return error_text(self.error)

    @classmethod
    def from_job(
        cls,
        job: Job,
        assets: list[AssetCard],
        failed_sources: list[FailedSource],
        extra: dict[str, Any] | None = None,
    ) -> Self:
        return cls(
            job_id=job.id,
            task=job.task,
            status=job.status,
            error=job.error,
            created_at=job.created_at,
            params=job.params,
            assets=assets,
            failed_sources=failed_sources,
            hidden=job.hidden_at is not None,
            made_by=job.made_by,
            **(extra or {}),
        )


class TaskCard(JobCard):
    task_label: str
    poll_prefix: str
    result_kind: str = "image"

    def per_file(self) -> list[Self]:
        if not self.assets:
            return [self]
        cards: list[Self] = []
        for position, asset in enumerate(self.assets):
            card = self.model_copy()
            card.assets = [asset]
            card.failed_sources = self.failed_sources if position == 0 else []
            cards.append(card)
        return cards


class CloneCard(TaskCard):
    drive_uploads: list[DriveUpload] = Field(default_factory=list)
    source: CloneSource | None = None


class CloneLinksCard(TaskCard):
    review: CloneFromLink | None = None
    saved_here: bool = True

    @classmethod
    @override
    def from_job(
        cls,
        job: Job,
        assets: list[AssetCard],
        failed_sources: list[FailedSource],
        extra: dict[str, Any] | None = None,
    ) -> Self:
        paths = job.local_paths()
        saved = bool(paths) and paths[0] is not None
        return super().from_job(
            job,
            assets,
            failed_sources,
            {"saved_here": saved, **(extra or {})},
        )

    @property
    def link(self) -> str:
        return str(self.params.get("link", ""))

    @property
    def missing_review(self) -> str | None:
        if self.status is not JobStatus.DONE or self.review is not None:
            return None
        return ReviewReason.NOT_STARTED if self.saved_here else ReviewReason.NOT_SAVED

    @property
    def review_settled(self) -> bool:
        if self.status is not JobStatus.DONE:
            return self.status is JobStatus.FAILED
        return self.review is None or not self.review.running
