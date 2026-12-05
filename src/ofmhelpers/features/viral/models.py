# Copyright (C) 2026 jpkrajewski

from pathlib import Path
lazy from datetime import datetime

from pydantic import BaseModel, Field

from ofmhelpers.db.documents.jobs import JobStatus
from ofmhelpers.db.jobs.schema import Job, ResultFile
from ofmhelpers.features.jobs.models import AssetCard
from ofmhelpers.features.jobs.schema import error_reason
from ofmhelpers.integrations.apify.instagram import ApifyItemError, ApifyReel

__all__ = ["ApifyItemError", "ApifyReel", "SavedReel", "ViralFind"]


class SavedReel(BaseModel):
    reel: ApifyReel
    path: Path


class ViralFind(BaseModel):
    reels: list[SavedReel]
    scanned: int
    cost_usd: float


class ViralFile(ResultFile):
    code: str
    url: str
    plays: int
    likes: int | None = None
    comments: int | None = None
    posted_at: datetime | None = None
    seconds: float | None = None


class ViralReel(BaseModel):
    file: AssetCard
    stored: ViralFile

    @property
    def code(self) -> str:
        return self.stored.code

    @property
    def plays(self) -> int:
        return self.stored.plays

    @property
    def likes(self) -> int | None:
        return self.stored.likes

    @property
    def seconds(self) -> float | None:
        return self.stored.seconds

    @property
    def posted_at(self) -> datetime | None:
        return self.stored.posted_at


class ViralSearch(BaseModel):
    job_id: str
    profile: str
    status: JobStatus
    error: str | None = None
    created_at: float
    scanned: int | None = None
    cost_usd: float | None = None
    reels: list[ViralReel] = Field(default_factory=list)

    @property
    def error_reason(self) -> str:
        return error_reason(self.error)

    @classmethod
    def of(cls, job: Job, files: list[AssetCard]) -> ViralSearch:
        reels: list[ViralReel] = []
        for stored, file in zip(_stored(job), files, strict=False):
            reels.append(ViralReel(file=file, stored=stored))
        return cls(
            job_id=job.id,
            profile=job.params.get("profile", ""),
            status=job.status,
            error=job.error,
            created_at=job.created_at,
            scanned=job.params.get("scanned"),
            cost_usd=job.params.get("cost_usd"),
            reels=reels,
        )


def _stored(job: Job) -> list[ViralFile]:
    if job.status != JobStatus.DONE or not isinstance(job.result, list):
        return []
    model_validate_results: list[ViralFile] = []
    for entry in job.result:
        model_validate_results.append(ViralFile.model_validate(entry))
    return model_validate_results
