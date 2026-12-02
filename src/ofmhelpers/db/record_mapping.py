# Copyright (C) 2026 jpkrajewski

from typing import Any, overload
lazy from collections.abc import Iterable

from pydantic import BaseModel
lazy from sqlalchemy import Row

lazy from ofmhelpers.db.models import Base


@overload
def record_from_row[RecordT: BaseModel](
    record_type: type[RecordT],
    row: Base | Row[tuple[Any, ...]],
) -> RecordT: ...


@overload
def record_from_row[RecordT: BaseModel](
    record_type: type[RecordT],
    row: None,
) -> None: ...


def record_from_row[RecordT: BaseModel](
    record_type: type[RecordT],
    row: Base | Row[tuple[Any, ...]] | None,
) -> RecordT | None:
    if row is None:
        return None
    return record_type.model_validate(row, from_attributes=True)


def records_from_rows[RecordT: BaseModel](
    record_type: type[RecordT],
    rows: Iterable[Base | Row[tuple[Any, ...]]],
) -> list[RecordT]:
    records: list[RecordT] = []
    for row in rows:
        records.append(record_from_row(record_type, row))
    return records
