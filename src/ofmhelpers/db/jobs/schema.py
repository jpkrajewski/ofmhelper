# Copyright (C) 2026 jpkrajewski

from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, JsonValue

from ofmhelpers.db.documents.jobs import JobMeta, JobPreview, JobStatus


class DownloadResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    url: str
    success: bool
    output_paths: list[Path] = Field(default_factory=list)
    error: str | None = None
    again_error: str | None = None


class JobHeader(BaseModel):
    task: str
    actor: str | None


class ResultFile(BaseModel):
    name: str
    path: str | None
    remote_url: str | None = None


class JobCost(BaseModel):
    model_config = ConfigDict(frozen=True)

    usd: Decimal | None = None
    estimated: bool = False


class Job(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    task: str
    params: dict[str, Any] = Field(default_factory=dict)
    user_id: int | None = None
    status: JobStatus = JobStatus.RUNNING
    result: list[Any] | dict[str, Any] | str | None = None
    error: str | None = None
    created_at: float
    finished_at: float | None = None
    preview: JobPreview | None = None
    hidden_at: float | None = None
    meta: JobMeta = Field(default_factory=JobMeta)
    cost_usd: Decimal | None = None
    cost_estimated: bool = False
    creator_id: int | None = None
    made_by: str | None = None

    @property
    def actor(self) -> str | None:
        return None if self.user_id is None else str(self.user_id)

    @property
    def _entries(self) -> list[JsonValue]:
        result = self.result
        if isinstance(result, list) and result and isinstance(result[0], dict):
            return result
        return []

    @property
    def is_grouped(self) -> bool:
        entries = self._entries
        first = entries[0] if entries else None
        return isinstance(first, dict) and "success" in first

    def result_files(self) -> list[ResultFile]:
        if self.is_grouped:
            return []
        model_validate_results: list[ResultFile] = []
        for entry in self._entries:
            model_validate_results.append(ResultFile.model_validate(entry))
        return model_validate_results

    def local_paths(self) -> list[str | None]:
        if self.is_grouped:
            strs: list[str | None] = []
            for download in self.download_results():
                for output_path in download.output_paths:
                    strs.append(str(output_path))
            return strs
        paths: list[str | None] = []
        for result_file in self.result_files():
            paths.append(result_file.path)
        return paths

    def download_results(self) -> list[DownloadResult]:
        if not self.is_grouped:
            return []
        model_validate_results: list[DownloadResult] = []
        for entry in self._entries:
            model_validate_results.append(DownloadResult.model_validate(entry))
        return model_validate_results


class JobPage(BaseModel):
    model_config = ConfigDict(frozen=True)

    jobs: list[Job]
    total: int


class Created(BaseModel):
    model_config = ConfigDict(frozen=True)

    since: float | None = None
    until: float | None = None


class PageFilter(BaseModel):
    model_config = ConfigDict(frozen=True)

    status: str | None = None
    hidden: bool | None = None
    by_use: bool = False
    created: Created = Field(default_factory=Created)
    not_uploaded: bool = False


class GalleryFilter(BaseModel):
    model_config = ConfigDict(frozen=True)

    filters: PageFilter = Field(default_factory=PageFilter)
    reader: int | None = None


class GalleryJobs(BaseModel):
    jobs: list[Job]
    next_offset: int | None


class JobCount(BaseModel):
    model_config = ConfigDict(frozen=True)

    actor: str
    task: str
    count: int


class SpendPeriod(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    from_ts: float
    to_ts: float


class Spend(BaseModel):
    model_config = ConfigDict(frozen=True)

    user_id: int
    period: str
    runs: int
    usd: Decimal
    estimated_usd: Decimal
    unpriced: int


class UserDay(BaseModel):
    model_config = ConfigDict(frozen=True)

    user_id: int
    day: date
    first_login_at: float | None = None
    last_login_at: float | None = None
    logout_at: float | None = None
    idle_logout_at: float | None = None
    reels: int = 0
    usd: Decimal | None = None


class SessionSpan(BaseModel):
    model_config = ConfigDict(frozen=True)

    user_id: int
    start_at: float
    end_at: float | None = None
    next_at: float | None = None
    last_job_at: float | None = None


class RecordedJob(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    task: str
    user_id: int
    status: str = "done"
    created_at: float
    finished_at: float | None = None
    params: dict[str, Any] = Field(default_factory=dict)
    result: list[Any] | dict[str, Any] | str | None = None
    error: str | None = None
    meta: JobMeta = Field(default_factory=JobMeta)
    cost_usd: Decimal | None = None
    cost_estimated: bool = False


class JobParams(BaseModel):
    model_config = ConfigDict(frozen=True)

    params: dict[str, Any] = Field(default_factory=dict)


class Named(BaseModel):
    model_config = ConfigDict(frozen=True)

    fragment: str
    used_at: float | None = None
    running: bool = False
    in_result: bool = False
