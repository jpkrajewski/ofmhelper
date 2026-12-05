# Copyright (C) 2026 jpkrajewski

lazy from datetime import datetime

from sqlalchemy import delete, insert

from ofmhelpers.db.models import FarmAuditRow
from ofmhelpers.db.session import session_scope
lazy from ofmhelpers.db.farm_audit.schema import FarmAuditEntry


class FarmAuditRepository:
    def add(self, entry: FarmAuditEntry) -> None:
        with session_scope() as s:
            s.execute(insert(FarmAuditRow).values(entry.model_dump()))

    def remove_older(self, before: datetime) -> int:
        row = FarmAuditRow
        with session_scope() as s:
            gone = s.execute(
                delete(row).where(row.happened_at < before).returning(row.id),
            )
            return len(gone.all())
