# Copyright (C) 2026 jpkrajewski

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert

from ofmhelpers.db.clone_examples.schema import CloneExample
from ofmhelpers.db.models import CloneExampleRow
from ofmhelpers.db.record_mapping import record_from_row, records_from_rows
from ofmhelpers.db.session import session_scope


class CloneExampleRepository:
    def every(self) -> list[CloneExample]:
        with session_scope() as s:
            return records_from_rows(
                CloneExample,
                s.scalars(
                    select(CloneExampleRow).order_by(
                        CloneExampleRow.position,
                        CloneExampleRow.id,
                    ),
                ).all(),
            )

    def get(self, example_id: int) -> CloneExample | None:
        with session_scope() as s:
            return record_from_row(CloneExample, s.get(CloneExampleRow, example_id))

    def add(self, job_id: str, title: str, prompt: str) -> CloneExample:
        last = select(CloneExampleRow.position).order_by(
            CloneExampleRow.position.desc(),
        )
        with session_scope() as s:
            position = (s.execute(last.limit(1)).scalar_one_or_none() or 0) + 1
            return record_from_row(
                CloneExample,
                s.scalars(
                    insert(CloneExampleRow)
                    .values(
                        job_id=job_id,
                        title=title,
                        prompt=prompt,
                        position=position,
                    )
                    .on_conflict_do_update(
                        constraint="uq_clone_examples_job_id",
                        set_={"title": title, "prompt": prompt},
                    )
                    .returning(CloneExampleRow),
                ).one(),
            )

    def remove(self, example_id: int) -> bool:
        with session_scope() as s:
            gone = s.execute(
                delete(CloneExampleRow)
                .where(CloneExampleRow.id == example_id)
                .returning(CloneExampleRow.id),
            )
            return bool(gone.all())
