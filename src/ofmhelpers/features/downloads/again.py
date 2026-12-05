# Copyright (C) 2026 jpkrajewski

import logging
from datetime import UTC, datetime
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from ofmhelpers.db.documents.jobs import JobStatus
from ofmhelpers.db.downloads import store
from ofmhelpers.db.jobs.store import get_job, hide_job, running_with_links
from ofmhelpers.features.downloads.constants import downloads_constants
from ofmhelpers.features.jobs.schema import JobQueued, error_reason
from ofmhelpers.features.refusals import NotFoundError
lazy from ofmhelpers.db.downloads.schema import Download
lazy from ofmhelpers.db.jobs.schema import Job
lazy from ofmhelpers.features.downloads.restarts import RESTARTS

logger = logging.getLogger(__name__)


class Seen(BaseModel):
    model_config = ConfigDict(frozen=True)

    new: list[str]
    jobs: list[str]


class StoredFile(BaseModel):
    path: str


def _here(files: list[Download]) -> bool:
    return all(f.stored and Path(f.file_path).is_file() for f in files)


class Again(BaseModel):
    model_config = ConfigDict(frozen=True)
    actor: str

    @property
    def _user_id(self) -> int | None:
        return int(self.actor) if self.actor.isdecimal() else None

    def _touched_jobs(self, links: list[str], found: list[Download]) -> list[str]:
        by_link: dict[str, list[Download]] = {}
        for file in found:
            by_link.setdefault(file.url, []).append(file)
        now = datetime.now(UTC)
        jobs: list[str] = []
        for link in links:
            files = by_link.get(link)
            if not files:
                continue
            job_id = files[0].job_id
            store.touch(job_id, link, now)
            if job_id in jobs:
                continue
            jobs.append(job_id)
            hide_job(job_id, self.actor, hidden=False)
            if not _here(files):
                self._fetch_again(job_id)
        return jobs

    def sort_out(self, links: list[str]) -> Seen:
        user_id = self._user_id
        found = store.newest_of(user_id, links) if user_id is not None else []
        jobs = self._touched_jobs(links, found)
        have = set()
        for file in found:
            have.add(file.url)
        waiting = []
        for each_link in links:
            if each_link not in have:
                waiting.append(each_link)
        running = running_with_links(downloads_constants().tasks, self.actor, waiting)
        items = []
        for running_item in running:
            if running_item.id not in jobs:
                items.append(running_item.id)
        jobs += items
        busy = set()
        for each_job in running:
            for url in each_job.params.get("urls", []):
                busy.add(url)
        new_2 = []
        for waiting_item in waiting:
            if waiting_item not in busy:
                new_2.append(waiting_item)
        return Seen(new=new_2, jobs=jobs)

    def _fetch_again(self, job_id: str) -> Job:
        job = get_job(job_id, self.actor)
        if job is None or job.task not in downloads_constants().tasks:
            raise NotFoundError(downloads_constants().no_download)
        if job.status is JobStatus.RUNNING or _here(store.of_job(job.id)):
            return job
        if RESTARTS[job.task].replay(job):
            logger.info("download job %s is fetched again", job.id)
        return job

    def replay(self, job_id: str) -> JobQueued:
        return JobQueued(job_id=self._fetch_again(job_id).id)

    def stored_file(self, job_id: str, position: int) -> StoredFile:
        job = get_job(job_id, self.actor)
        file = store.get(job_id, position) if job is not None else None
        if job is None or file is None:
            raise NotFoundError(downloads_constants().no_download)
        stored = file.asset_path
        if not file.stored or not stored or not Path(stored).is_file():
            raise NotFoundError(_why_not(job, file.url))
        return StoredFile(path=str(Path(stored).resolve()))


def removed(job_id: str, position: int) -> bool:
    file = store.get(job_id, position)
    return file is not None and not file.stored


def _why_not(job: Job, link: str) -> str:
    failed = next(
        (r.again_error for r in job.download_results() if r.url == link),
        None,
    )
    return error_reason(failed) if failed else downloads_constants().not_here
