# Copyright (C) 2026 jpkrajewski

import uuid
from datetime import date

import pytest
from pydantic import BaseModel, ValidationError
from sqlalchemy import insert, select, text
from sqlalchemy.exc import StatementError

from ofmhelpers.db.documents.report_runs import DayCount, ReportMarks
from ofmhelpers.db.models import ReportRunRow
from ofmhelpers.db.record_mapping import record_from_row, records_from_rows
from ofmhelpers.db.records import ReportRunRecord
from ofmhelpers.db.session import session_scope

DAY = date(2026, 12, 1)


class SentRun(BaseModel):
    name: str
    sent: bool


def _report_name() -> str:
    return f"typed-{uuid.uuid4().hex[:8]}"


def _stored(name: str, marks: ReportMarks) -> None:
    with session_scope() as s:
        s.execute(
            insert(ReportRunRow).values(
                name=name,
                day=DAY,
                ran_at=1.0,
                sent=True,
                marks=marks,
            ),
        )


def test_a_typed_json_column_reads_back_as_its_model():
    name = _report_name()
    marks = ReportMarks(links={7: {DAY: DayCount(views=3, clicks=1)}})
    _stored(name, marks)

    with session_scope() as s:
        row = s.scalars(select(ReportRunRow).where(ReportRunRow.name == name)).one()

        assert row.marks == marks


def test_a_stored_json_value_that_does_not_fit_its_model_is_refused_on_read():
    name = _report_name()
    with session_scope() as s:
        s.execute(
            text(
                "INSERT INTO report_runs (name, day, ran_at, sent, marks) "
                'VALUES (:name, :day, 1, true, \'{"links": "not a map"}\')',
            ),
            {"name": name, "day": DAY},
        )

    with session_scope() as s, pytest.raises(ValidationError):
        s.scalars(select(ReportRunRow).where(ReportRunRow.name == name)).one()


def test_a_dict_that_does_not_fit_the_model_is_refused_before_it_is_written():
    with session_scope() as s, pytest.raises(StatementError) as refused:
        s.execute(
            insert(ReportRunRow).values(
                name=_report_name(),
                day=DAY,
                ran_at=1.0,
                sent=True,
                marks={"links": "not a map"},
            ),
        )

    assert isinstance(refused.value.orig, ValidationError)


def test_record_from_row_reads_an_orm_row_into_its_generated_record():
    name = _report_name()
    marks = ReportMarks(links={1: {DAY: DayCount(views=5)}})
    _stored(name, marks)

    with session_scope() as s:
        record = record_from_row(
            ReportRunRecord,
            s.scalars(select(ReportRunRow).where(ReportRunRow.name == name)).one(),
        )

    assert record == ReportRunRecord(
        name=name,
        day=DAY,
        ran_at=1.0,
        sent=True,
        marks=marks,
    )


def test_record_from_row_turns_no_row_into_none():
    with session_scope() as s:
        found = record_from_row(
            ReportRunRecord,
            s.scalars(
                select(ReportRunRow).where(ReportRunRow.name == _report_name()),
            ).one_or_none(),
        )

    assert found is None


def test_records_from_rows_reads_labelled_columns_by_their_labels():
    names = sorted([_report_name(), _report_name()])
    for name in names:
        _stored(name, ReportMarks())

    with session_scope() as s:
        runs = records_from_rows(
            SentRun,
            s.execute(
                select(ReportRunRow.name, ReportRunRow.sent)
                .where(ReportRunRow.name.in_(names))
                .order_by(ReportRunRow.name),
            ).all(),
        )

    assert runs == [
        SentRun(name=names[0], sent=True),
        SentRun(name=names[1], sent=True),
    ]
