# Copyright (C) 2026 jpkrajewski

lazy from pathlib import Path

import generate_db_records
import pytest
from pydantic import BaseModel
from sqlalchemy import DateTime, LargeBinary, Numeric, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from ofmhelpers.db.encrypted import EncryptedText
from ofmhelpers.db.json_column import PydanticJSONB


class Mark(BaseModel):
    views: int


class SampleBase(DeclarativeBase):
    pass


class GadgetRow(SampleBase):
    __tablename__ = "gadgets"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    price: Mapped[float | None] = mapped_column(Numeric(12, 4), nullable=True)
    seen_at: Mapped[str] = mapped_column(DateTime(timezone=True), nullable=False)
    token: Mapped[str] = mapped_column(EncryptedText, nullable=False)
    hidden_token: Mapped[str] = mapped_column(
        EncryptedText,
        nullable=False,
        deferred=True,
    )
    mark: Mapped[Mark | None] = mapped_column(PydanticJSONB(Mark), nullable=True)
    marks: Mapped[list[Mark]] = mapped_column(PydanticJSONB(list[Mark]), nullable=False)


class BlobBase(DeclarativeBase):
    pass


class BlobRow(BlobBase):
    __tablename__ = "blobs"

    id: Mapped[int] = mapped_column(primary_key=True)
    content: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)


def test_each_column_type_becomes_its_record_field_schema() -> None:
    schema = generate_db_records.records_schema(SampleBase)

    record = schema.definitions["GadgetRecord"]
    mark = f"{Mark.__module__}.Mark"
    assert record.properties == {
        "id": {"type": "integer"},
        "name": {"type": "string"},
        "price": {"anyOf": [{"type": "string", "format": "decimal"}, {"type": "null"}]},
        "seen_at": {"type": "string", "format": "date-time"},
        "token": {"type": "string", "customTypePath": "pydantic.SecretStr"},
        "mark": {
            "anyOf": [{"type": "object", "customTypePath": mark}, {"type": "null"}],
        },
        "marks": {
            "type": "array",
            "items": {"type": "object", "customTypePath": mark},
        },
    }
    assert record.required == [
        "id",
        "name",
        "price",
        "seen_at",
        "token",
        "mark",
        "marks",
    ]


def test_a_column_type_without_a_record_type_stops_the_generator_naming_the_column():
    with pytest.raises(
        generate_db_records.UnknownColumnTypeError,
        match=r"blobs\.content",
    ):
        generate_db_records.records_schema(BlobBase)


def test_the_committed_records_file_matches_a_fresh_generation():
    assert generate_db_records.main(["--check"]) == 0


def test_check_fails_when_the_records_file_differs_from_a_fresh_generation(
    tmp_path: Path,
):
    stale = tmp_path / "records.py"
    stale.write_text(
        generate_db_records.OUTPUT.read_text(encoding="utf-8") + "\n\nx = 1\n",
        encoding="utf-8",
    )

    assert generate_db_records.main(["--check", "--output", str(stale)]) == 1
