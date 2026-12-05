# Copyright (C) 2026 jpkrajewski

import time

from sqlalchemy import insert, select

from ofmhelpers.db.cached_repository import CachedRepository
from ofmhelpers.db.clone_ai_checks.schema import CloneAiCheck, StoredCloneAiCheck
from ofmhelpers.db.models import CloneAiCheckRow
from ofmhelpers.db.session import session_scope


def _check(row: CloneAiCheckRow) -> StoredCloneAiCheck:
    return StoredCloneAiCheck.model_validate(row, from_attributes=True)


class CloneAiCheckRepository(CachedRepository):
    cache_namespace = "clone_ai_check"

    def add(
        self,
        check: CloneAiCheck,
        user_id: int | None,
        job_id: str | None,
        file_index: int | None,
    ) -> StoredCloneAiCheck:
        with session_scope() as s:
            row = s.execute(
                insert(CloneAiCheckRow)
                .values(check.model_dump(mode="json"))
                .values(
                    user_id=user_id,
                    job_id=job_id,
                    file_index=file_index,
                    created_at=time.time(),
                )
                .returning(CloneAiCheckRow),
            ).scalar_one()
            return _check(row)

    def get(self, check_id: int) -> StoredCloneAiCheck | None:
        with session_scope() as s:
            row = s.get(CloneAiCheckRow, check_id)
            return _check(row) if row else None

    def for_jobs(self, job_ids: list[str]) -> list[StoredCloneAiCheck]:
        if not job_ids:
            return []
        with session_scope() as s:
            rows = s.execute(
                select(CloneAiCheckRow)
                .where(CloneAiCheckRow.job_id.in_(job_ids))
                .order_by(CloneAiCheckRow.id),
            ).scalars()
            _checks: list[StoredCloneAiCheck] = []
            for row_item in rows:
                _checks.append(_check(row_item))
            return _checks
