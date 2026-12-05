# Copyright (C) 2026 jpkrajewski

import argparse
import logging
import random
import uuid
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict

from ofmhelpers.config import settings
from ofmhelpers.db.documents.jobs import (
    GenerationRecord,
    JobMeta,
    JobStatus,
    TaskStatus,
)
from ofmhelpers.db.jobs.schema import Job, PageFilter, RecordedJob
from ofmhelpers.db.jobs.store import add_recorded, delete_recorded, list_jobs_page
from ofmhelpers.db.users import store as users
from ofmhelpers.db.users.schema import Role, User
from ofmhelpers.features.clone_pricing.cost import cost_of
from ofmhelpers.features.clone_pricing.errors import UnpricedError
from ofmhelpers.features.clone_pricing.loaders import clone_targets
from ofmhelpers.features.clone_pricing.pricing import clone_pricing
from ofmhelpers.features.previews.render import previews_dir
from ofmhelpers.features.refusals import NotFoundError, RefusedError
from ofmhelpers.features.vas.constants import vas_constants
from ofmhelpers.log import configure_logging

logger = logging.getLogger(__name__)

PREFIX = "seed-"
DAYS_BACK = (0, 1, 2, 3, 5, 6, 9, 12, 16, 20)
FLAGGED = "Flagged content: the provider refused this video"


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True)

    provider: str
    model: str
    usd: float | None = None


GENERATED = (
    _Model(provider="kie", model="kie:seedream/4.5-edit", usd=0.0325),
    _Model(provider="apiyi", model="apiyi:gemini-3-pro-image", usd=0.09),
    _Model(provider="apiyi", model="apiyi:gemini-3.1-flash-image", usd=0.055),
    _Model(
        provider="higgsfield",
        model="higgsfield:alibaba/wan-3.0/reference-to-video",
    ),
)


class Seeded(BaseModel):
    va: str
    days: int
    clones: int = 0
    failed_clones: int = 0
    generations: int = 0
    downloads: int = 0
    events: int = 0


class Cleared(BaseModel):
    jobs: int
    previews: int


class _Sources(BaseModel):
    clones: list[Job]
    generations: list[Job]
    downloads: list[Job]


def _development_only() -> None:
    if settings.infra.production:
        msg = "Made-up data is for development only"
        raise RefusedError(msg)


def _va(name: str) -> User:
    wanted = name.strip().lower()
    for user in users.list_users():
        if user.role == Role.VA and wanted in (user.name.lower(), user.email.lower()):
            return user
    msg = f"No VA named {name}"
    raise NotFoundError(msg)


def _team(va: User) -> frozenset[str]:
    owner = va.owner_id or va.id
    vas = []
    for assistant in users.vas_of(owner):
        vas.append(str(assistant.id))
    return frozenset([str(owner), *vas])


def _real(task: str, team: frozenset[str]) -> list[Job]:
    done = PageFilter(status="done")
    found = list_jobs_page({task}, 0, vas_constants().sources, team, done).jobs
    jobs_2: list[Job] = []
    for job in found:
        if not job.id.startswith(PREFIX) and job.result:
            jobs_2.append(job)
    return jobs_2


def _new_id() -> str:
    return PREFIX + uuid.uuid4().hex[:8]


def _generation(provider: str, model: str, usd: float | None) -> GenerationRecord:
    return GenerationRecord(
        provider=provider,
        model=model,
        task_id=f"seed-{uuid.uuid4()}",
        state=TaskStatus.DONE,
        cost_usd=usd,
        seconds=180.0,
        key_tail="SEED",
    )


class _Work(BaseModel):
    model_config = ConfigDict(frozen=True)

    va: User

    def _row(
        self,
        task: str,
        at: float,
        source: Job,
        params: dict[str, Any],
        meta: JobMeta,
    ) -> RecordedJob:
        cost = cost_of(params, meta.generations)
        return RecordedJob(
            id=_new_id(),
            task=task,
            user_id=self.va.id,
            created_at=at,
            finished_at=at + 240,
            params=params,
            result=source.result,
            meta=meta,
            cost_usd=cost.usd,
            cost_estimated=cost.estimated,
        )

    def clone(self, at: float, source: Job, provider: str, seconds: int) -> RecordedJob:
        target = clone_targets()[provider]
        price = clone_pricing()[provider]
        params = {
            **source.params,
            "provider": provider,
            "model": target.model,
            "resolution": vas_constants().resolution,
            "duration": seconds,
        }
        per_second = price.per_second(vas_constants().resolution) * price.usd_per_credit
        reported = per_second * seconds if provider == "kie" else None
        meta = JobMeta(generations=[_generation(provider, target.model, reported)])
        return self._row(
            "clone",
            at,
            source,
            params,
            meta,
        )

    def failed(self, at: float, source: Job) -> RecordedJob:
        return RecordedJob(
            id=_new_id(),
            task="clone",
            user_id=self.va.id,
            status="failed",
            created_at=at,
            finished_at=at + 60,
            params=source.params,
            error=FLAGGED,
        )

    def generated(
        self,
        at: float,
        source: Job,
        model: _Model,
        seconds: int,
    ) -> RecordedJob:
        params = {**source.params, "provider": model.provider, "model": model.model}
        if model.usd is None:
            params |= {"resolution": vas_constants().resolution, "duration": seconds}
        made = _generation(model.provider, model.model, model.usd)
        return self._row(
            source.task,
            at,
            source,
            params,
            JobMeta(generations=[made]),
        )

    def download(self, at: float, source: Job) -> RecordedJob:
        return RecordedJob(
            id=_new_id(),
            task=source.task,
            user_id=self.va.id,
            created_at=at,
            finished_at=at + 20,
            params=source.params,
            result=source.result,
        )

    def event(self, task: str, at: float) -> RecordedJob:
        params = {"email": self.va.email, "with": "va"} if task == "login" else {}
        return RecordedJob(
            id=_new_id(),
            task=task,
            user_id=self.va.id,
            created_at=at,
            finished_at=at,
            params=params,
        )

    def day(
        self,
        start: float,
        sources: _Sources,
        rng: random.Random,
        back: int,
    ) -> list[RecordedJob]:
        moment = start + 9 * vas_constants().hour + rng.randint(0, 40) * 60
        rows = [self.event("login", moment)]
        providers = _priced_providers()
        for number in range(rng.randint(4, 8) if sources.clones else 0):
            moment += rng.randint(12, 45) * 60
            source = rng.choice(sources.clones)
            provider = providers[(back + number) % len(providers)]
            rows.append(self.clone(moment, source, provider, rng.randint(5, 14)))
        if sources.clones and back % 2 == 0:
            moment += 10 * 60
            rows.append(self.failed(moment, rng.choice(sources.clones)))
        for number in range(2 if sources.generations else 0):
            moment += rng.randint(5, 20) * 60
            source = rng.choice(sources.generations)
            model = GENERATED[(back + number) % len(GENERATED)]
            rows.append(self.generated(moment, source, model, rng.randint(5, 10)))
        for source in rng.sample(sources.downloads, min(2, len(sources.downloads))):
            moment += rng.randint(2, 10) * 60
            rows.append(self.download(moment, source))
        left = "idle_logout" if back % 2 else "logout"
        rows.append(self.event(left, moment + rng.randint(5, 30) * 60))
        return rows


def _priced_providers() -> list[str]:
    found = []
    for name, price in clone_pricing().items():
        if not price.billable:
            continue
        try:
            price.per_second(vas_constants().resolution)
        except UnpricedError:  # silent: an unpriced provider is skipped
            continue
        found.append(name)
    return found


def _zone() -> ZoneInfo:
    return ZoneInfo(settings.reports.timezone)


def _rows(va: User, sources: _Sources, now: datetime) -> list[RecordedJob]:
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    rows: list[RecordedJob] = []
    for back in DAYS_BACK:
        rng = random.Random(f"{va.id}:{back}")  # noqa: S311
        start = (midnight - timedelta(days=back)).timestamp()
        rows += _Work(va=va).day(start, sources, rng, back)
    rows_2: list[RecordedJob] = []
    for row in rows:
        if row.created_at <= now.timestamp():
            rows_2.append(row)
    return rows_2


def _count(rows: list[RecordedJob], va: User) -> Seeded:
    clones = []
    for row in rows:
        if row.task == "clone":
            clones.append(row)
    events = []
    for each_r in rows:
        if each_r.task in ("login", "logout", "idle_logout"):
            events.append(each_r)
    downloads = []
    for each_r_2 in rows:
        if each_r_2.task.startswith("download"):
            downloads.append(each_r_2)
    unique_items = set()
    for event in events:
        unique_items.add(event.created_at // 86400)
    return Seeded(
        va=va.label,
        days=len(unique_items),
        clones=sum(1 for clone in clones if clone.status == JobStatus.DONE),
        failed_clones=sum(1 for clone in clones if clone.status == JobStatus.FAILED),
        generations=len(rows) - len(clones) - len(events) - len(downloads),
        downloads=len(downloads),
        events=len(events),
    )


def seed(name: str, now: datetime | None = None) -> Seeded:
    _development_only()
    va = _va(name)
    clear()
    team = _team(va)
    sources = _Sources(
        clones=_real("clone", team),
        generations=_real("ai", team),
        downloads=_real("download_media", team),
    )
    rows = _rows(va, sources, now or datetime.now(_zone()))
    add_recorded(rows)
    found = _count(rows, va)
    logger.info("made-up history for %s: %s", va.label, found.model_dump())
    return found


def clear() -> Cleared:
    _development_only()
    gone = delete_recorded(PREFIX)
    previews = []
    for preview in previews_dir().glob(f"{PREFIX}*"):
        if preview.is_file():
            previews.append(preview)
    for path in previews:
        path.unlink(missing_ok=True)
    return Cleared(jobs=gone, previews=len(previews))


def _main() -> None:
    parser = argparse.ArgumentParser(description="A VA's made-up history (dev).")
    commands = parser.add_subparsers(dest="command", required=True)
    seeding = commands.add_parser("seed", help="write a made-up month for a VA")
    seeding.add_argument("va", help="the VA's name or email")
    commands.add_parser("clear", help="delete every made-up row")
    args = parser.parse_args()
    configure_logging()
    if args.command == "seed":
        print(seed(args.va).model_dump_json())
    else:
        print(clear().model_dump_json())


if __name__ == "__main__":
    _main()
