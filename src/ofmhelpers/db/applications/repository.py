# Copyright (C) 2026 jpkrajewski

import time
import uuid

from sqlalchemy import insert, select

from ofmhelpers.db.applications.schema import Application, ApplicationFields
from ofmhelpers.db.cached_repository import CachedRepository, cached, invalidates_cache
from ofmhelpers.db.models import ApplicationRow
from ofmhelpers.db.record_mapping import record_from_row, records_from_rows
from ofmhelpers.db.session import session_scope


class ApplicationRepository(CachedRepository):
    cache_namespace = "application"

    @invalidates_cache
    def add(self, fields: ApplicationFields) -> Application:
        with session_scope() as s:
            return record_from_row(
                Application,
                s.scalars(
                    insert(ApplicationRow)
                    .values(fields.model_dump())
                    .values(id=uuid.uuid4().hex[:8], created_at=time.time())
                    .returning(ApplicationRow),
                ).one(),
            )

    @cached
    def list_all(self) -> list[Application]:
        with session_scope() as s:
            return records_from_rows(
                Application,
                s.scalars(
                    select(ApplicationRow).order_by(ApplicationRow.created_at.desc()),
                ).all(),
            )

    @invalidates_cache
    def delete(self, application_id: str) -> bool:
        with session_scope() as s:
            row = s.get(ApplicationRow, application_id)
            if row is None:
                return False
            s.delete(row)
            return True
