# Copyright (C) 2026 jpkrajewski

from ofmhelpers.db.documents.jobs import JobStatus
from ofmhelpers.features.jobs.constants import jobs_constants
from ofmhelpers.media.exports import exports
lazy from ofmhelpers.db.jobs.schema import Job


def stage_of(job: Job) -> str | None:
    if job.status != JobStatus.RUNNING or job.preview is None:
        return None
    name = job.params.get("export") or ("capcut" if job.params.get("capcut") else None)
    choice = exports().get(str(name)) if name else None
    if choice is None or choice.name == jobs_constants().original:
        return jobs_constants().saving
    return f"Generated. Encoding: {choice.label}…"
