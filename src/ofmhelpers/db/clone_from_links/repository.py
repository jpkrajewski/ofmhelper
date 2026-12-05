# Copyright (C) 2026 jpkrajewski

import time

from sqlalchemy import (
    ColumnElement,
    Update,
    and_,
    case,
    exists,
    func,
    or_,
    select,
    update,
)
from sqlalchemy.dialects.postgresql import insert

from ofmhelpers.db.cached_repository import CachedRepository
from ofmhelpers.db.clone_ai_checks.schema import CloneFromLink, ReviewStatus
from ofmhelpers.db.clone_from_links.constants import clone_from_links_constants
from ofmhelpers.db.documents.jobs import JobStatus
from ofmhelpers.db.jobs.schema import Job
from ofmhelpers.db.models import CloneFromLinkRow, JobRow
from ofmhelpers.db.session import session_scope


def _review(row: CloneFromLinkRow) -> CloneFromLink:
    return CloneFromLink.model_validate(row, from_attributes=True)


def _held(claimed: float | None) -> ColumnElement[bool]:
    started = CloneFromLinkRow.started_at
    return started.is_(None) if claimed is None else started == claimed


def _changed(statement: Update) -> bool:
    with session_scope() as s:
        found = s.execute(statement.returning(CloneFromLinkRow.id))
        return found.scalar_one_or_none() is not None


class CloneFromLinkRepository(CachedRepository):
    cache_namespace = "clone_from_link"

    def start(
        self,
        job_id: str,
        file_index: int,
        user_id: int,
        path: str | None,
        stale_before: float,
    ) -> int | None:
        added = insert(CloneFromLinkRow).values(
            job_id=job_id,
            file_index=file_index,
            user_id=user_id,
            status=ReviewStatus.CHECKING,
            check_id=None,
            folder_name=None,
            drive_file_id=None,
            drive_url=None,
            error=None,
            path=path,
            attempts=0,
            created_at=time.time(),
            started_at=None,
            finished_at=None,
        )
        fresh = added.excluded
        since = func.coalesce(CloneFromLinkRow.started_at, CloneFromLinkRow.created_at)
        with session_scope() as s:
            found = s.execute(
                added.on_conflict_do_update(
                    constraint="uq_clone_from_links_file",
                    set_={
                        "status": fresh.status,
                        "check_id": fresh.check_id,
                        "folder_name": fresh.folder_name,
                        "drive_file_id": fresh.drive_file_id,
                        "drive_url": fresh.drive_url,
                        "error": fresh.error,
                        "path": fresh.path,
                        "attempts": fresh.attempts,
                        "created_at": fresh.created_at,
                        "started_at": fresh.started_at,
                        "finished_at": fresh.finished_at,
                    },
                    where=and_(
                        CloneFromLinkRow.user_id == user_id,
                        or_(
                            CloneFromLinkRow.status == ReviewStatus.FAILED,
                            and_(
                                CloneFromLinkRow.status.in_(
                                    clone_from_links_constants().running,
                                ),
                                since < stale_before,
                            ),
                        ),
                    ),
                ).returning(CloneFromLinkRow.id),
            )
            return found.scalar_one_or_none()

    def get(self, review_id: int) -> CloneFromLink | None:
        with session_scope() as s:
            row = s.get(CloneFromLinkRow, review_id)
            return _review(row) if row else None

    def claim(self, review_id: int) -> CloneFromLink | None:
        with session_scope() as s:
            claimed = s.execute(
                update(CloneFromLinkRow)
                .where(
                    CloneFromLinkRow.id == review_id,
                    CloneFromLinkRow.status.in_(clone_from_links_constants().running),
                    CloneFromLinkRow.started_at.is_(None),
                )
                .values(started_at=time.time(), attempts=CloneFromLinkRow.attempts + 1)
                .returning(CloneFromLinkRow),
            ).scalar_one_or_none()
            return _review(claimed) if claimed else None

    def for_jobs(
        self,
        job_ids: list[str],
        user_id: int | None = None,
    ) -> list[CloneFromLink]:
        if not job_ids:
            return []
        query = select(CloneFromLinkRow).where(CloneFromLinkRow.job_id.in_(job_ids))
        if user_id is not None:
            query = query.where(CloneFromLinkRow.user_id == user_id)
        with session_scope() as s:
            rows = s.execute(
                query.order_by(CloneFromLinkRow.job_id, CloneFromLinkRow.file_index),
            ).scalars()
            _reviews: list[CloneFromLink] = []
            for row_item in rows:
                _reviews.append(_review(row_item))
            return _reviews

    def checked(
        self,
        review_id: int,
        claimed: float | None,
        check_id: int | None,
        folder_name: str,
    ) -> bool:
        return _changed(
            update(CloneFromLinkRow)
            .where(
                CloneFromLinkRow.id == review_id,
                CloneFromLinkRow.status == ReviewStatus.CHECKING,
                _held(claimed),
            )
            .values(
                status=ReviewStatus.UPLOADING,
                check_id=check_id,
                folder_name=folder_name,
            ),
        )

    def finish(
        self,
        review_id: int,
        *,
        claimed: float | None,
        drive_file_id: str | None = None,
        drive_url: str | None = None,
        error: str | None = None,
    ) -> bool:
        return _changed(
            update(CloneFromLinkRow)
            .where(
                CloneFromLinkRow.id == review_id,
                CloneFromLinkRow.status.in_(clone_from_links_constants().running),
                _held(claimed),
            )
            .values(
                status=ReviewStatus.FAILED if error else ReviewStatus.DONE,
                drive_file_id=drive_file_id,
                drive_url=drive_url,
                error=error,
                finished_at=time.time(),
            ),
        )

    def cut_off(self, stale_before: float) -> list[CloneFromLink]:
        with session_scope() as s:
            rows = s.execute(
                select(CloneFromLinkRow)
                .where(
                    CloneFromLinkRow.status.in_(clone_from_links_constants().running),
                    CloneFromLinkRow.started_at < stale_before,
                )
                .order_by(CloneFromLinkRow.id),
            ).scalars()
            _reviews: list[CloneFromLink] = []
            for row_item in rows:
                _reviews.append(_review(row_item))
            return _reviews

    def never_claimed(self, created_before: float) -> list[CloneFromLink]:
        with session_scope() as s:
            rows = s.execute(
                select(CloneFromLinkRow)
                .where(
                    CloneFromLinkRow.status.in_(clone_from_links_constants().running),
                    CloneFromLinkRow.started_at.is_(None),
                    CloneFromLinkRow.created_at < created_before,
                )
                .order_by(CloneFromLinkRow.id),
            ).scalars()
            _reviews: list[CloneFromLink] = []
            for row_item in rows:
                _reviews.append(_review(row_item))
            return _reviews

    def release(self, review_id: int, claimed: float | None) -> bool:
        return _changed(
            update(CloneFromLinkRow)
            .where(
                CloneFromLinkRow.id == review_id,
                CloneFromLinkRow.status.in_(clone_from_links_constants().running),
                _held(claimed),
            )
            .values(started_at=None),
        )

    def failed_since(self, since: float) -> list[CloneFromLink]:
        with session_scope() as s:
            rows = s.execute(
                select(CloneFromLinkRow)
                .where(
                    CloneFromLinkRow.status == ReviewStatus.FAILED,
                    CloneFromLinkRow.drive_file_id.is_(None),
                    CloneFromLinkRow.finished_at > since,
                )
                .order_by(CloneFromLinkRow.id),
            ).scalars()
            _reviews: list[CloneFromLink] = []
            for row_item in rows:
                _reviews.append(_review(row_item))
            return _reviews

    def reopen(self, review_id: int, finished_at: float | None) -> bool:
        return _changed(
            update(CloneFromLinkRow)
            .where(
                CloneFromLinkRow.id == review_id,
                CloneFromLinkRow.status == ReviewStatus.FAILED,
                CloneFromLinkRow.finished_at == finished_at,
            )
            .values(
                status=case(
                    (
                        CloneFromLinkRow.folder_name.is_not(None),
                        ReviewStatus.UPLOADING,
                    ),
                    else_=ReviewStatus.CHECKING,
                ),
                error=None,
                finished_at=None,
                started_at=None,
            ),
        )

    def unreviewed_jobs(self, task: str, since: float) -> list[Job]:
        reviewed = exists().where(CloneFromLinkRow.job_id == JobRow.id)
        with session_scope() as s:
            rows = s.execute(
                select(
                    JobRow.id,
                    JobRow.task,
                    JobRow.user_id,
                    JobRow.status,
                    JobRow.result,
                    JobRow.created_at,
                )
                .where(
                    JobRow.task == task,
                    JobRow.status == JobStatus.DONE,
                    JobRow.finished_at > since,
                    ~reviewed,
                )
                .order_by(JobRow.created_at),
            ).all()
        jobs: list[Job] = []
        for row in rows:
            jobs.append(Job.model_validate(row, from_attributes=True))
        return jobs
