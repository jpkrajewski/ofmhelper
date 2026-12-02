# Copyright (C) 2026 jpkrajewski

from sqlalchemy import ColumnElement, select

from ofmhelpers.db.audit_log.models import AuditEntry
from ofmhelpers.db.models import AuditLogRow
from ofmhelpers.db.record_mapping import records_from_rows
from ofmhelpers.db.session import session_scope


class AuditLogRepository:
    def _newest(self, where: list[ColumnElement[bool]], limit: int) -> list[AuditEntry]:
        log = AuditLogRow
        with session_scope() as s:
            return records_from_rows(
                AuditEntry,
                s.scalars(
                    select(log).where(*where).order_by(log.id.desc()).limit(limit),
                ).all(),
            )

    def history(self, table: str, row_id: str, limit: int = 100) -> list[AuditEntry]:
        log = AuditLogRow
        return self._newest(
            [log.table_name == table, log.row_id == row_id],
            limit=limit,
        )

    def by_actor(self, actor_id: int, limit: int = 100) -> list[AuditEntry]:
        return self._newest([AuditLogRow.actor_id == actor_id], limit=limit)

    def of_owner(self, owner_id: int, limit: int = 100) -> list[AuditEntry]:
        return self._newest([AuditLogRow.owner_id == owner_id], limit=limit)
