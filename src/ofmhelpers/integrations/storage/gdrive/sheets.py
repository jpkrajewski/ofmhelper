# Copyright (C) 2026 jpkrajewski

import io
from datetime import date, datetime
from typing import Any

lazy from openpyxl import load_workbook
lazy from openpyxl.cell.cell import Cell

from ofmhelpers.integrations.storage.gdrive.constants import gdrive_constants
from ofmhelpers.integrations.storage.models import (
    DriveSheet,
    SheetTab,
)


def _value(cell: Cell) -> date | str | None:
    value: Any = cell.value
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value).strip()
    target = cell.hyperlink.target if cell.hyperlink else None
    if target and not text.startswith(gdrive_constants().link):
        return str(target).strip()
    return text or None


def _rows(cells: list[list[date | str | None]]) -> list[list[date | str | None]]:
    last = max((i for i, row in enumerate(cells) if any(row)), default=-1)
    return cells[: last + 1]


def read_xlsx(content: bytes) -> DriveSheet:
    book = load_workbook(io.BytesIO(content), data_only=True)
    tabs = []
    for tab in book.worksheets:
        items = []
        for row in tab.iter_rows():
            _values = []
            for row_item in row:
                _values.append(_value(row_item))
            items.append(_values)
        tabs.append(
            SheetTab(
                name=tab.title,
                rows=_rows(items),
            ),
        )
    return DriveSheet(
        tabs=tabs,
    )
