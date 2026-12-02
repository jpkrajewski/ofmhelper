# Copyright (C) 2026 jpkrajewski

from functools import lru_cache
lazy from datetime import date

from ofmhelpers.db.report_runs.repository import ReportRunRepository
lazy from ofmhelpers.db.documents.report_runs import ReportMarks
lazy from ofmhelpers.db.report_runs.models import ReportRun


@lru_cache(maxsize=1)
def _repository() -> ReportRunRepository:
    return ReportRunRepository()


def last_run(name: str) -> ReportRun | None:
    return _repository().last(name)


def claim(
    name: str,
    day: date,
    ran_at: float,
    *,
    sent: bool,
    marks: ReportMarks,
) -> bool:
    return _repository().claim(
        name,
        day,
        ran_at,
        sent=sent,
        marks=marks,
    )
