# Copyright (C) 2026 jpkrajewski

import secrets
from types import MappingProxyType
lazy from pathlib import Path

from pydantic import BaseModel

from ofmhelpers.cache import JobQueue, QueueName
from ofmhelpers.cache.lock import locked
from ofmhelpers.config import settings
from ofmhelpers.db.documents.drive_folders import DriveFile
from ofmhelpers.db.documents.jobs import JobStatus
from ofmhelpers.db.drive_folders.models import DriveBoard, DriveCard
from ofmhelpers.db.jobs.schema import Job
from ofmhelpers.db.jobs.store import list_batch
from ofmhelpers.db.users.store import refresh_token
from ofmhelpers.features.jobs.runner import start_job
from ofmhelpers.features.refusals import NotFoundError, RefusedError
from ofmhelpers.features.threads.constants import threads_constants
from ofmhelpers.features.threads.tasks import (
    TASK,
    Pictures,
    PicturesRun,
    make_pictures,
)
lazy from ofmhelpers.features.storage.service import StorageServiceFolders

NO_DRIVE = "Connect Google Drive first"


class ReelPictures(BaseModel):
    reel: DriveFile
    job: Job | None = None
    ahead: int | None = None

    @property
    def making(self) -> bool:
        return self.job is not None and self.job.status is JobStatus.RUNNING

    @property
    def failed(self) -> bool:
        return self.job is not None and self.job.status is JobStatus.FAILED

    @staticmethod
    def made_of(job: Job | None) -> Pictures | None:
        if job is None or job.status is not JobStatus.DONE:
            return None
        return Pictures.model_validate(job.result)

    @property
    def made(self) -> Pictures | None:
        return self.made_of(self.job)

    @property
    def place(self) -> float:
        if self.job is None:
            return 3e10
        group = {JobStatus.RUNNING: 0, JobStatus.DONE: 1, JobStatus.FAILED: 2}
        when = self.job.finished_at or self.job.created_at
        return group[self.job.status] * 1e10 - when


class ThreadsFolder(BaseModel):
    card: DriveCard
    reels: list[ReelPictures]
    connected: bool

    @property
    def making(self) -> bool:
        return any(r.making for r in self.reels)


class ThreadsProgress(BaseModel):
    making: int
    made: int


class PhoneCards(BaseModel):
    board: DriveBoard
    progress: dict[int, ThreadsProgress]


class Threads:
    def __init__(
        self,
        *,
        uid: int,
        folders: StorageServiceFolders,
        login_id: int,
    ) -> None:
        self.uid = uid
        self.folders = folders
        self.login_id = login_id

    @classmethod
    def phone_cards(cls, uid: int, folders: StorageServiceFolders) -> PhoneCards:
        cards = folders.saved_board(viewer=uid)
        progress = {}
        for card in cards.cards:
            jobs = list_batch(TASK, str(card.target.login_id), str(uid))
            progress[card.target.login_id] = ThreadsProgress(
                making=sum(1 for job in jobs if job.status is JobStatus.RUNNING),
                made=sum(1 for job in jobs if job.status is JobStatus.DONE),
            )
        return PhoneCards(board=cards, progress=progress)

    def _card(self) -> DriveCard:
        found = next(
            (
                c
                for c in self.folders.saved_board(viewer=self.uid).cards
                if c.target.login_id == self.login_id
            ),
            None,
        )
        if found is None or not found.account_folder_id:
            raise NotFoundError(threads_constants().no_folder)
        return found

    def _all_jobs(self) -> list[Job]:
        return list_batch(TASK, str(self.login_id), str(self.uid))

    def _jobs(self) -> MappingProxyType[str, Job]:
        mapping = {}
        for job in self._all_jobs():
            mapping[job.params["key"]] = job
        return MappingProxyType(mapping)

    def open(self) -> ThreadsFolder:
        card = self._card()
        jobs = self._jobs()
        line = JobQueue(name=QueueName.MEDIA).line()
        reels = []
        for posted_item in card.scan.posted:
            if posted_item.kind == "video":
                reels.append(
                    ReelPictures(
                        reel=posted_item,
                        job=jobs.get(posted_item.id),
                        ahead=line.ahead(jobs[posted_item.id].id)
                        if posted_item.id in jobs
                        else None,
                    ),
                )
        return ThreadsFolder(
            card=card,
            reels=sorted(reels, key=lambda reel_item: reel_item.place),
            connected=bool(refresh_token(self.uid)),
        )

    def start(self, key: str) -> None:
        card = self._card()
        reel = next(
            (f for f in card.scan.posted if f.id == key and f.kind == "video"),
            None,
        )
        if reel is None:
            raise NotFoundError(threads_constants().no_reel)
        if not refresh_token(self.uid):
            raise RefusedError(NO_DRIVE)
        lock = f"threads:start:{self.uid}:{self.login_id}:{key}"
        with locked(lock, threads_constants().start_lock_s):
            latest = self._jobs().get(key)
            if latest is not None and latest.status is JobStatus.RUNNING:
                return
            run = PicturesRun(
                login_id=self.login_id,
                key=key,
                reel_name=reel.name,
                account_folder_id=card.account_folder_id or "",
                seed=secrets.token_hex(4),
                preset=settings.threads.preset,
            )
            params = run.model_dump()
            params["batch"] = str(self.login_id)
            kwargs = run.model_dump()
            kwargs["user_id"] = self.uid
            start_job(
                TASK,
                params,
                make_pictures,
                kwargs,
                actor=str(self.uid),
                queue=QueueName.MEDIA,
                job_timeout=settings.threads.job_timeout_s,
            )

    def picture(self, key: str, name: str) -> Path:
        latest = self._jobs().get(key)
        shown = ReelPictures.made_of(latest)
        if latest is None or shown is None or name not in shown.names:
            raise NotFoundError(threads_constants().no_picture)
        path = PicturesRun.model_validate(latest.params).here(self.uid) / name
        if not path.is_file():
            raise NotFoundError(threads_constants().no_picture)
        return path
