# Copyright (C) 2026 jpkrajewski

from contextlib import contextmanager
lazy from collections.abc import Iterator

from sqlalchemy import delete, or_, select, update
from sqlalchemy.exc import IntegrityError

from ofmhelpers.db.devices.repository import DuplicateError
from ofmhelpers.db.models import PicturePresetRow
from ofmhelpers.db.picture_presets.schema import PicturePreset
from ofmhelpers.db.session import session_scope


def _preset(row: PicturePresetRow) -> PicturePreset:
    return PicturePreset(
        id=row.id,
        owner_id=row.user_id,
        name=row.name,
        prompt=row.prompt,
        images=list(row.images),
        aspect_ratio=row.aspect_ratio,
    )


@contextmanager
def _unique_name(name: str) -> Iterator[None]:
    try:
        yield
    except IntegrityError as exc:
        msg = f"A preset named {name!r} already exists"
        raise DuplicateError(msg) from exc


class PicturePresetRepository:
    def visible(self, viewer: int, shared_by: int) -> list[PicturePreset]:
        with session_scope() as s:
            rows = s.execute(
                select(PicturePresetRow)
                .where(
                    or_(
                        PicturePresetRow.user_id == viewer,
                        PicturePresetRow.user_id == shared_by,
                    ),
                )
                .order_by(PicturePresetRow.name, PicturePresetRow.id),
            ).scalars()
            _presets: list[PicturePreset] = []
            for row_item in rows:
                _presets.append(_preset(row_item))
            return _presets

    def get(self, preset_id: int) -> PicturePreset | None:
        with session_scope() as s:
            row = s.get(PicturePresetRow, preset_id)
            return _preset(row) if row is not None else None

    def create(
        self,
        owner: int,
        name: str,
        prompt: str,
        images: list[str],
        aspect_ratio: str | None = None,
    ) -> PicturePreset:
        row = PicturePresetRow(
            user_id=owner,
            name=name,
            prompt=prompt,
            images=images,
            aspect_ratio=aspect_ratio,
        )
        with _unique_name(name), session_scope() as s:
            s.add(row)
            s.flush()
            return _preset(row)

    def update(  # noqa: PLR0913, PLR0917
        self,
        preset_id: int,
        owner: int,
        name: str,
        prompt: str,
        images: list[str],
        aspect_ratio: str | None = None,
    ) -> PicturePreset | None:
        with _unique_name(name), session_scope() as s:
            row = s.execute(
                update(PicturePresetRow)
                .where(
                    PicturePresetRow.id == preset_id,
                    PicturePresetRow.user_id == owner,
                )
                .values(
                    name=name,
                    prompt=prompt,
                    images=images,
                    aspect_ratio=aspect_ratio,
                )
                .returning(PicturePresetRow),
            ).scalar_one_or_none()
            return _preset(row) if row is not None else None

    def delete(self, preset_id: int, owner: int) -> bool:
        with session_scope() as s:
            gone = s.execute(
                delete(PicturePresetRow)
                .where(
                    PicturePresetRow.id == preset_id,
                    PicturePresetRow.user_id == owner,
                )
                .returning(PicturePresetRow.id),
            )
            return bool(gone.all())
