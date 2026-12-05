# Copyright (C) 2026 jpkrajewski

from abc import ABC, abstractmethod
from datetime import UTC, datetime

from pydantic import BaseModel

from ofmhelpers.db.documents.jobs import JobStatus
from ofmhelpers.db.jobs.store import history
from ofmhelpers.db.users.store import list_users
from ofmhelpers.features.jobs.schema import ActionLogEntry
lazy from ofmhelpers.db.jobs.schema import Job


class StatusLinks(ABC):
    @abstractmethod
    def of(self, job: Job) -> str | None: ...


class AuditView(BaseModel):
    jobs: list[ActionLogEntry]
    any_running: bool


class _Person(BaseModel):
    email: str | None
    role: str = "user"


def _entry(
    job: Job,
    person: _Person,
    me: str,
    links: StatusLinks,
) -> ActionLogEntry:
    mine = job.actor == me
    return ActionLogEntry(
        task=job.task,
        actor=person.email,
        actor_role=person.role,
        status=job.status,
        params=job.params if mine else {},
        status_url=links.of(job) if mine else None,
        created_at_display=datetime.fromtimestamp(job.created_at, UTC).strftime(
            "%H:%M:%S",
        ),
    )


def view(viewer: str, links: StatusLinks) -> AuditView:
    who = {}
    for user in list_users():
        who[str(user.id)] = _Person(email=user.email, role=str(user.role))
    entries: list[ActionLogEntry] = []
    running = False
    for job in history():
        person = who.get(job.actor or "", _Person(email=job.actor))
        entries.append(_entry(job, person, viewer, links))
        running = running or job.status is JobStatus.RUNNING
    return AuditView(jobs=entries, any_running=running)
