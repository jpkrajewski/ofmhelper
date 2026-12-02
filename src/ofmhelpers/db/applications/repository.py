# Copyright (C) 2026 jpkrajewski

import time
import uuid

from sqlalchemy import insert, select

from ofmhelpers.db.applications.schema import Application, ApplicationFields
from ofmhelpers.db.cached_repository import CachedRepository, cached, invalidates_cache
from ofmhelpers.db.models import ApplicationRow
from ofmhelpers.db.session import session_scope


def _application(row: ApplicationRow) -> Application:
    return Application(
        id=row.id,
        first_name=row.first_name,
        last_name=row.last_name,
        email=row.email,
        phone=row.phone,
        telegram_handle=row.telegram_handle,
        instagram_handle=row.instagram_handle,
        monthly_revenue=row.monthly_revenue,
        experience_level=row.experience_level,
        goals=row.goals,
        created_at=row.created_at,
    )


class ApplicationRepository(CachedRepository):
    cache_namespace = "application"

    @invalidates_cache
    def add(self, fields: ApplicationFields) -> Application:
        with session_scope() as s:
            row = s.execute(
                insert(ApplicationRow)
                .values(fields.model_dump())
                .values(id=uuid.uuid4().hex[:8], created_at=time.time())
                .returning(ApplicationRow),
            ).scalar_one()
            return _application(row)

    @cached
    def list_all(self) -> list[Application]:
        with session_scope() as s:
            rows = (
                s.execute(
                    select(ApplicationRow).order_by(ApplicationRow.created_at.desc()),
                )
                .scalars()
                .all()
            )
            return [_application(r) for r in rows]

    @invalidates_cache
    def delete(self, application_id: str) -> bool:
        with session_scope() as s:
            row = s.get(ApplicationRow, application_id)
            if row is None:
                return False
            s.delete(row)
            return True
