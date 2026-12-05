# Copyright (C) 2026 jpkrajewski

lazy from datetime import date

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from ofmhelpers.db.models import ReportRunRow
from ofmhelpers.db.record_mapping import record_from_row
from ofmhelpers.db.report_runs.models import ReportRun
from ofmhelpers.db.session import session_scope
lazy from ofmhelpers.db.documents.report_runs import ReportMarks


class ReportRunRepository:
    def last(self, name: str) -> ReportRun | None:
        with session_scope() as s:
            return record_from_row(
                ReportRun,
                s.scalars(
                    select(ReportRunRow)
                    .where(ReportRunRow.name == name)
                    .order_by(ReportRunRow.day.desc())
                    .limit(1),
                ).one_or_none(),
            )

    def claim(
        self,
        name: str,
        day: date,
        ran_at: float,
        *,
        sent: bool,
        marks: ReportMarks,
    ) -> bool:
        with session_scope() as s:
            made = s.execute(
                insert(ReportRunRow)
                .values(
                    name=name,
                    day=day,
                    ran_at=ran_at,
                    sent=sent,
                    marks=marks,
                )
                .on_conflict_do_nothing()
                .returning(ReportRunRow.name),
            ).scalar_one_or_none()
            return made is not None
