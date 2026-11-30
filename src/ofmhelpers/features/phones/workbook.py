# Copyright (C) 2026 jpkrajewski

from functools import lru_cache
from io import BytesIO

lazy from openpyxl import Workbook
lazy from openpyxl.cell import WriteOnlyCell
lazy from openpyxl.styles import Alignment, Font
lazy from openpyxl.utils import get_column_letter
lazy from openpyxl.worksheet._write_only import WriteOnlyWorksheet

from ofmhelpers.db.devices.catalog import ServiceKind, services
lazy from ofmhelpers.db.devices.models import Device, DeviceLogin

MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

_PHONE_HEADERS = [
    "Phone",
    "Phone number",
    "Model",
    "Color",
    "Owner",
]


@lru_cache(maxsize=1)
def _header_font() -> Font:
    return Font(bold=True)


@lru_cache(maxsize=1)
def _wrap() -> Alignment:
    return Alignment(wrap_text=True, vertical="top")


def _phone_cells(device: Device) -> list[str]:
    return [
        device.label,
        device.phone_number,
        device.model_label if device.id else "",
        device.finish.label if device.finish else "",
        device.owner,
    ]


def _name(login: DeviceLogin) -> str:
    if login.provider:
        return f"{login.provider}: {login.username}"
    return login.username


def _row(sheet: WriteOnlyWorksheet, values: list[str], header: bool = False) -> None:  # noqa: FBT001, FBT002
    cells = []
    for value in values:
        cell = WriteOnlyCell(sheet, value=value)
        cell.data_type = "s"
        if header:
            cell.font = _header_font()
        else:
            cell.alignment = _wrap()
        cells.append(cell)
    sheet.append(cells)


def _widths(sheet: WriteOnlyWorksheet, count: int, width: int = 22) -> None:
    for index in range(1, count + 1):
        sheet.column_dimensions[get_column_letter(index)].width = width


def _phones_sheet(book: Workbook, devices: list[Device]) -> None:
    used = {x.service for d in devices for x in d.logins}
    listed = [s for s in services().values() if s.key in used]
    headers = [*_PHONE_HEADERS]
    for service in listed:
        headers += [service.label, f"{service.label} password"]
        if service.kind is ServiceKind.SOCIAL:
            headers.append(f"{service.label} backup codes")
        headers.append(f"{service.label} notes")
    headers.append("Notes")
    sheet = book.create_sheet("Phones")
    _widths(sheet, len(headers))
    sheet.freeze_panes = "B2"
    _row(sheet, headers, header=True)
    for device in devices:
        values = _phone_cells(device)
        for service in listed:
            logins = [x for x in device.logins if x.service == service.key]
            values.append("\n".join(_name(login) for login in logins))
            values.append(
                "\n".join(login.password.get_secret_value() for login in logins),
            )
            if service.kind is ServiceKind.SOCIAL:
                values.append(
                    "\n\n".join(
                        login.backup_codes.get_secret_value() for login in logins
                    ),
                )
            values.append("\n".join(login.notes for login in logins))
        values.append(device.notes)
        _row(sheet, values)


def _logins_sheet(book: Workbook, devices: list[Device]) -> None:
    headers = [
        *_PHONE_HEADERS,
        "Service",
        "Username",
        "Password",
        "Backup codes",
        "Notes",
    ]
    sheet = book.create_sheet("Logins")
    _widths(sheet, len(headers))
    sheet.freeze_panes = "A2"
    _row(sheet, headers, header=True)
    for device in devices:
        for login in device.logins:
            _row(
                sheet,
                [
                    *_phone_cells(device),
                    login.label,
                    login.username,
                    login.password.get_secret_value(),
                    login.backup_codes.get_secret_value(),
                    login.notes,
                ],
            )


def build(devices: list[Device]) -> bytes:
    book = Workbook(write_only=True)
    _phones_sheet(book, devices)
    _logins_sheet(book, devices)
    out = BytesIO()
    book.save(out)
    return out.getvalue()
