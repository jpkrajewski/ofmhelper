# Copyright (C) 2026 jpkrajewski

from ofmhelpers.db.jobs.store import Readers, get_job, hide_job
from ofmhelpers.features.jobs.constants import jobs_constants
from ofmhelpers.features.jobs.schema import JobVisibility
from ofmhelpers.features.refusals import NotFoundError
lazy from ofmhelpers.db.jobs.schema import Job


def find(job_id: str, actors: Readers) -> Job | None:
    return get_job(job_id, actors)


def own(job_id: str, actors: Readers) -> Job:
    job = get_job(job_id, actors)
    if job is None:
        raise NotFoundError(jobs_constants().no_job)
    return job


def set_hidden(job_id: str, actors: Readers, *, hidden: bool) -> JobVisibility:
    job = hide_job(job_id, actors, hidden=hidden)
    if job is None:
        raise NotFoundError(jobs_constants().no_job)
    return JobVisibility(hidden=job.hidden_at is not None)
