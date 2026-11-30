# Copyright (C) 2026 jpkrajewski

import time
from contextlib import contextmanager
from typing import Any
lazy from collections.abc import Iterator

from pydantic import SecretStr, TypeAdapter
from sqlalchemy import (
    ColumnElement,
    SQLColumnExpression,
    delete,
    exists,
    func,
    select,
    update,
)
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError, StatementError
from sqlalchemy.orm import undefer_group
lazy from sqlalchemy.orm import Session

from ofmhelpers.db.cached_repository import CachedRepository, cached, invalidates_cache
from ofmhelpers.db.devices.models import (
    Device,
    DeviceLogin,
    LoginSecrets,
    attach_logins,
)
from ofmhelpers.db.devices.schema import AddedLogin, ArchivedLogin, LinkedLogin
from ofmhelpers.db.encrypted import VaultError
from ofmhelpers.db.models import DeviceLoginRow, DeviceRow, LoginRow
from ofmhelpers.db.owner_scope import mine
from ofmhelpers.db.session import session_scope


class DuplicateError(ValueError): ...


@contextmanager
def _writing(fields: dict[str, Any]) -> Iterator[None]:
    try:
        yield
    except IntegrityError as exc:
        text = str(exc.orig)
        if "uq_logins_identity" in text:
            msg = f"{fields['username']} is already saved: add it from its phone"
            raise DuplicateError(msg) from exc
        if "uq_devices_owner_label" in text:
            msg = f"A phone called {fields['label']} already exists"
            raise DuplicateError(msg) from exc
        raise
    except StatementError as exc:
        if isinstance(exc.orig, VaultError):
            raise exc.orig from exc
        raise


def _device(row: DeviceRow, logins: list[DeviceLogin]) -> Device:
    return Device(
        id=row.id,
        user_id=row.user_id,
        label=row.label,
        model_id=row.model_id,
        color_id=row.color_id,
        custom_model=row.custom_model,
        owner=row.owner,
        phone_number=row.phone_number,
        notes=row.notes,
        added_at=row.created_at.timestamp(),
        updated_at=row.updated_at.timestamp(),
        retired_at=row.retired_at,
        logins=logins,
    )


def _remember_phone_number(login: LoginRow, device: DeviceRow) -> None:
    if login.created_with_phone_number is None and device.phone_number:
        login.created_with_phone_number = device.phone_number


def _logins_of(s: Session, device_id: int) -> list[int]:
    return list(
        s.execute(
            select(DeviceLoginRow.login_id).where(
                DeviceLoginRow.device_id == device_id,
            ),
        ).scalars(),
    )


def _note_phone_number(s: Session, login_ids: list[int]) -> None:
    logins = s.execute(select(LoginRow).where(LoginRow.id.in_(login_ids))).scalars()
    for login in logins:
        number = login.created_with_phone_number
        if not number or number in login.notes.splitlines():
            continue
        login.notes = f"{login.notes}\n{number}" if login.notes else number


def _phoneless_rows(
    devices: list[Device],
    logins: dict[int, DeviceLogin],
    owner: int | None,
) -> list[Device]:
    linked: set[int] = set()
    for device in devices:
        for login in device.logins:
            linked.add(login.id)
    by_number: dict[str, Device] = {}
    for login in logins.values():
        if login.id in linked:
            continue
        number = login.created_with_phone_number or ""
        if number not in by_number:
            by_number[number] = Device(
                id=0,
                user_id=owner or 0,
                label="No phone",
                model_id=None,
                color_id=None,
                custom_model="",
                owner="",
                phone_number=number,
                notes="",
                added_at=0,
                updated_at=0,
                retired_at=None,
            )
        by_number[number].logins.append(login)
    return sorted(
        by_number.values(),
        key=lambda row: (not row.phone_number, row.phone_number),
    )


def _login_columns() -> list[SQLColumnExpression[Any]]:
    password = LoginRow.__table__.c.password
    codes = LoginRow.__table__.c.backup_codes
    return [
        LoginRow.id,
        LoginRow.service,
        LoginRow.provider,
        LoginRow.username,
        LoginRow.notes,
        func.extract("epoch", LoginRow.updated_at).label("updated_at"),
        (password != "").label("has_password"),
        (codes != "").label("has_codes"),
    ]


def _devices(
    s: Session,
    logins: dict[int, DeviceLogin],
    owner: int | None,
) -> list[Device]:
    rows = s.execute(
        select(DeviceRow)
        .where(*mine(DeviceRow.user_id, owner))
        .order_by(DeviceRow.label, DeviceRow.id),
    ).scalars()
    links: list[tuple[int, int]] = list(
        s.execute(
            select(DeviceLoginRow.device_id, DeviceLoginRow.login_id)
            .join(DeviceRow, DeviceRow.id == DeviceLoginRow.device_id)
            .where(*mine(DeviceRow.user_id, owner))
            .order_by(DeviceLoginRow.created_at, DeviceLoginRow.login_id),
        ).tuples(),
    )
    return attach_logins([_device(row, []) for row in rows], logins, links)


def _touch(s: Session, device_ids: list[int]) -> None:
    if device_ids:
        s.execute(
            update(DeviceRow)
            .where(DeviceRow.id.in_(device_ids))
            .values(updated_at=func.now()),
        )


def _phones_of(s: Session, login_ids: list[int]) -> list[int]:
    return list(
        s.execute(
            select(DeviceLoginRow.device_id)
            .where(DeviceLoginRow.login_id.in_(login_ids))
            .distinct(),
        ).scalars(),
    )


def _on_a_phone() -> ColumnElement[bool]:
    return exists().where(DeviceLoginRow.login_id == LoginRow.id)


class DeviceRepository(CachedRepository):
    cache_namespace = "device"

    @cached
    def list_all(self, owner: int | None = None) -> list[Device]:
        with session_scope() as s:
            rows = s.execute(
                select(*_login_columns()).where(
                    *mine(LoginRow.user_id, owner),
                    LoginRow.archived_at.is_(None),
                ),
            ).mappings()
            return _devices(s, {r["id"]: DeviceLogin(**r) for r in rows}, owner)

    def get(self, device_id: int, owner: int | None = None) -> Device | None:
        with session_scope() as s:
            row = s.get(DeviceRow, device_id)
            if row is None or (owner is not None and row.user_id != owner):
                return None
            logins = s.execute(
                select(*_login_columns())
                .join(DeviceLoginRow, DeviceLoginRow.login_id == LoginRow.id)
                .where(
                    DeviceLoginRow.device_id == device_id,
                    LoginRow.archived_at.is_(None),
                )
                .order_by(DeviceLoginRow.created_at, DeviceLoginRow.login_id),
            ).mappings()
            return _device(row, [DeviceLogin(**r) for r in logins])

    def export(self, owner: int | None = None) -> list[Device]:
        with session_scope() as s:
            logins = {
                r.id: DeviceLogin(
                    id=r.id,
                    service=r.service,
                    provider=r.provider,
                    username=r.username,
                    notes=r.notes,
                    password=SecretStr(r.password),
                    backup_codes=SecretStr(r.backup_codes),
                    updated_at=r.updated_at.timestamp(),
                    has_password=bool(r.password),
                    has_codes=bool(r.backup_codes),
                    created_with_phone_number=r.created_with_phone_number,
                )
                for r in s.execute(
                    select(LoginRow)
                    .options(undefer_group("secret"))
                    .where(
                        *mine(LoginRow.user_id, owner),
                        LoginRow.archived_at.is_(None),
                    ),
                ).scalars()
            }
            devices = _devices(s, logins, owner)
            return devices + _phoneless_rows(devices, logins, owner)

    def secrets(self, login_id: int, owner: int | None = None) -> LoginSecrets | None:
        with session_scope() as s:
            row = s.get(LoginRow, login_id)
            if row is None or (owner is not None and row.user_id != owner):
                return None
            return LoginSecrets(
                password=SecretStr(row.password),
                backup_codes=SecretStr(row.backup_codes),
            )

    def owner_of_login(self, login_id: int) -> int | None:
        with session_scope() as s:
            row = s.get(LoginRow, login_id)
            return row.user_id if row else None

    @invalidates_cache
    def add_device(self, fields: dict[str, Any], user_id: int) -> int:
        with _writing(fields), session_scope() as s:
            row = DeviceRow(**fields, user_id=user_id)
            s.add(row)
            s.flush()
            return row.id

    @invalidates_cache
    def update_device(
        self,
        device_id: int,
        fields: dict[str, Any],
        owner: int | None = None,
    ) -> bool:
        with _writing(fields), session_scope() as s:
            updated = s.execute(
                update(DeviceRow)
                .where(DeviceRow.id == device_id, *mine(DeviceRow.user_id, owner))
                .values(**fields)
                .returning(DeviceRow.id),
            )
            return updated.scalar_one_or_none() is not None

    @invalidates_cache
    def set_retired(
        self,
        device_id: int,
        *,
        retired: bool,
        owner: int | None = None,
    ) -> bool:
        now = time.time()
        with session_scope() as s:
            updated = s.execute(
                update(DeviceRow)
                .where(DeviceRow.id == device_id, *mine(DeviceRow.user_id, owner))
                .values(retired_at=now if retired else None)
                .returning(DeviceRow.id),
            )
            return updated.scalar_one_or_none() is not None

    @invalidates_cache
    def delete_device(self, device_id: int, owner: int | None = None) -> bool:
        with session_scope() as s:
            row = s.get(DeviceRow, device_id)
            if row is None or (owner is not None and row.user_id != owner):
                return False
            _note_phone_number(s, _logins_of(s, device_id))
            s.delete(row)
            return True

    @invalidates_cache
    def add_login(
        self,
        device_id: int,
        fields: dict[str, Any],
        owner: int | None = None,
    ) -> AddedLogin | None:
        with _writing(fields), session_scope() as s:
            device = s.get(DeviceRow, device_id)
            if device is None or (owner is not None and device.user_id != owner):
                return None
            row = s.execute(
                select(LoginRow).where(
                    LoginRow.service == fields["service"],
                    LoginRow.provider == fields["provider"],
                    LoginRow.username == fields["username"],
                    LoginRow.user_id == device.user_id,
                ),
            ).scalar_one_or_none()
            existed = row is not None
            revived = row is not None and row.archived_at is not None
            if row is not None:
                row.archived_at = None
            if row is None:
                row = LoginRow(**fields, user_id=device.user_id)
                s.add(row)
                s.flush()
            else:
                password, codes = fields["password"], fields["backup_codes"]
                for what, typed, saved in (
                    ("password", password, row.password),
                    ("backup codes", codes, row.backup_codes),
                ):
                    if typed and saved and typed != saved:
                        msg = (
                            f"{row.username} is already saved "
                            f"with other {what}: edit it instead"
                        )
                        raise DuplicateError(msg)
                if password and not row.password:
                    row.password = password
                if codes and not row.backup_codes:
                    row.backup_codes = codes
            _remember_phone_number(row, device)
            linked = s.execute(
                insert(DeviceLoginRow)
                .values(device_id=device_id, login_id=row.id)
                .on_conflict_do_nothing()
                .returning(DeviceLoginRow.login_id),
            ).scalar_one_or_none()
            if linked is None and not revived:
                msg = f"{row.username} is already on this phone"
                raise DuplicateError(msg)
            _touch(s, [device_id])
            return AddedLogin(id=row.id, existed=existed)

    @invalidates_cache
    def archive_logins(self, login_ids: list[int], owner: int | None = None) -> int:
        if not login_ids:
            return 0
        now = time.time()
        with session_scope() as s:
            done = s.execute(
                update(LoginRow)
                .where(
                    LoginRow.id.in_(login_ids),
                    *mine(LoginRow.user_id, owner),
                    LoginRow.archived_at.is_(None),
                )
                .values(archived_at=now)
                .returning(LoginRow.id),
            ).scalars()
            ids = list(done)
            if ids:
                _touch(s, _phones_of(s, ids))
            return len(ids)

    @invalidates_cache
    def restore_login(
        self,
        login_id: int,
        owner: int | None = None,
    ) -> ArchivedLogin | None:
        with session_scope() as s:
            row = s.get(LoginRow, login_id)
            if (
                row is None
                or row.archived_at is None
                or (owner is not None and row.user_id != owner)
            ):
                return None
            row.archived_at = None
            _touch(s, _phones_of(s, [login_id]))
            return ArchivedLogin(
                id=login_id,
                service=row.service,
                username=row.username,
            )

    def archived(self, owner: int | None = None) -> list[ArchivedLogin]:
        with session_scope() as s:
            rows = s.execute(
                select(
                    LoginRow.id,
                    LoginRow.service,
                    LoginRow.username,
                    LoginRow.archived_at,
                    DeviceRow.label,
                )
                .outerjoin(DeviceLoginRow, DeviceLoginRow.login_id == LoginRow.id)
                .outerjoin(DeviceRow, DeviceRow.id == DeviceLoginRow.device_id)
                .where(
                    *mine(LoginRow.user_id, owner),
                    LoginRow.archived_at.is_not(None),
                )
                .order_by(LoginRow.archived_at.desc(), LoginRow.id, DeviceRow.label),
            )
            found: dict[int, ArchivedLogin] = {}
            for login_id, service, username, archived_at, label in rows:
                login = found.setdefault(
                    login_id,
                    ArchivedLogin(
                        id=login_id,
                        service=service,
                        username=username,
                        archived_at=archived_at or 0,
                        on=[],
                    ),
                )
                if label is not None:
                    login.on.append(label)
            return list(found.values())

    @invalidates_cache
    def update_login(
        self,
        login_id: int,
        fields: dict[str, Any],
        owner: int | None = None,
    ) -> bool:
        with _writing(fields), session_scope() as s:
            row = s.get(LoginRow, login_id)
            if row is None or (owner is not None and row.user_id != owner):
                return False
            for name, value in fields.items():
                setattr(row, name, value)
            s.flush()
            _touch(s, _phones_of(s, [login_id]))
            return True

    @invalidates_cache
    def unlink_login(
        self,
        device_id: int,
        login_id: int,
        owner: int | None = None,
    ) -> bool:
        with session_scope() as s:
            device = s.get(DeviceRow, device_id)
            if device is None or (owner is not None and device.user_id != owner):
                return False
            removed = s.execute(
                delete(DeviceLoginRow)
                .where(
                    DeviceLoginRow.device_id == device_id,
                    DeviceLoginRow.login_id == login_id,
                )
                .returning(DeviceLoginRow.login_id),
            ).scalar_one_or_none()
            if removed is None:
                return False
            _note_phone_number(s, [login_id])
            _touch(s, [device_id])
            return True

    @invalidates_cache
    def link_login(
        self,
        device_id: int,
        login_id: int,
        owner: int | None = None,
    ) -> LinkedLogin | None:
        with session_scope() as s:
            device = s.get(DeviceRow, device_id)
            login = s.get(LoginRow, login_id)
            if (
                device is None
                or login is None
                or login.archived_at is not None
                or device.user_id != login.user_id
                or (owner is not None and device.user_id != owner)
            ):
                return None
            inserted = s.execute(
                insert(DeviceLoginRow)
                .values(device_id=device_id, login_id=login_id)
                .on_conflict_do_nothing()
                .returning(DeviceLoginRow.login_id),
            ).scalar_one_or_none()
            if inserted is not None:
                _remember_phone_number(login, device)
                _touch(s, [device_id])
            return LinkedLogin(service=login.service, inserted=inserted is not None)

    @cached
    def phoneless(self, owner: int | None = None) -> list[DeviceLogin]:
        with session_scope() as s:
            rows = s.execute(
                select(*_login_columns())
                .where(
                    *mine(LoginRow.user_id, owner),
                    LoginRow.archived_at.is_(None),
                    ~_on_a_phone(),
                )
                .order_by(LoginRow.updated_at.desc(), LoginRow.id),
            ).mappings()
            return TypeAdapter(list[DeviceLogin]).validate_python(list(rows))
