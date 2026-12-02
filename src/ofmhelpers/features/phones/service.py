# Copyright (C) 2026 jpkrajewski

import datetime as dt
from contextlib import contextmanager
from types import MappingProxyType
lazy from collections.abc import Iterator

from pydantic import BaseModel, ConfigDict

from ofmhelpers.cache.lock import lock_held
from ofmhelpers.config import settings
from ofmhelpers.db.devices import store
from ofmhelpers.db.devices.catalog import (
    catalog,
    find_model,
    services,
    tracked_services,
)
from ofmhelpers.db.devices.catalog.schema import Catalog, LoginService
from ofmhelpers.db.devices.models import (
    Device,
    DeviceLogin,
    LoginFields,
    LoginSecrets,
    PhoneQuery,
)
from ofmhelpers.db.devices.schema import (
    ArchivedLogin,
    AssignAccount,
    PhoneSort,
    PlaceLogin,
)
from ofmhelpers.db.encrypted import VaultError
from ofmhelpers.db.tracked_accounts.store import get_account
from ofmhelpers.features.accounts.tracker import track_login
from ofmhelpers.features.phones import workbook
from ofmhelpers.features.phones.catalog.render import render as draw
from ofmhelpers.features.phones.errors import SecretsUnreadableError
from ofmhelpers.features.refusals import (
    ConflictError,
    NotFoundError,
    TryAgainError,
    duplicate_refused,
)
from ofmhelpers.features.storage import jobs as storage_jobs
lazy from ofmhelpers.db.devices.models import DeviceFields
lazy from ofmhelpers.features.storage.service import StorageServiceFolders


@contextmanager
def reading_secrets() -> Iterator[None]:
    try:
        yield
    except VaultError as exc:
        raise SecretsUnreadableError(str(exc)) from exc


class Assigning(BaseModel):
    handle: str
    service: str
    account_id: int | None = None
    login_id: int | None = None

    @property
    def one_per_phone(self) -> bool:
        found = services().get(self.service)
        return found is not None and bool(found.tracked_platform)


class PageView(BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    assigning: Assigning | None
    devices: list[Device]
    retired: list[Device]
    phoneless: list[DeviceLogin]
    archived: list[ArchivedLogin]
    total: int
    logins: int
    owners: list[str]
    sorts: type[PhoneSort]
    default_sort: PhoneSort
    services: MappingProxyType[str, LoginService]
    catalog: Catalog


class Workbook(BaseModel):
    content: bytes
    name: str
    phones: int
    logins: int


class LoginAdded(BaseModel):
    id: int
    linked: bool


def _assigning(account_id: int | None, scope: int) -> Assigning | None:
    account = get_account(account_id, scope) if account_id is not None else None
    service = tracked_services().get(account.platform) if account else None
    if account is None or service is None:
        return None
    return Assigning(handle=account.handle, service=service.key, account_id=account.id)


def _placing(login_id: int | None, phoneless: list[DeviceLogin]) -> Assigning | None:
    for login in phoneless:
        if login.id == login_id:
            return Assigning(
                handle=login.username,
                service=login.service,
                login_id=login.id,
            )
    return None


def page_view(query: PhoneQuery, scope: int) -> PageView:
    devices = store.list_devices(scope)
    active = []
    for device in devices:
        if not device.retired:
            active.append(device)
    phoneless = store.phoneless_logins(scope)
    items = []
    for active_item in active:
        if query.matches(active_item):
            items.append(active_item)
    items_2 = []
    for each_d in devices:
        if each_d.retired:
            items_2.append(each_d)
    unique_owners = set()
    for each_d_2 in active:
        if each_d_2.owner:
            unique_owners.add(each_d_2.owner)
    return PageView(
        assigning=_assigning(query.assign, scope) or _placing(query.place, phoneless),
        devices=query.ordered(items),
        retired=query.ordered(items_2),
        phoneless=phoneless,
        archived=store.archived_logins(scope),
        total=len(active),
        logins=sum(len(d.logins) for d in active),
        owners=sorted(unique_owners, key=str.lower),
        sorts=PhoneSort,
        default_sort=PhoneQuery().sort,
        services=services(),
        catalog=catalog(),
    )


def drawing(model: str, color: str) -> str:
    found = find_model(model)
    phone = found.model if found else None
    finish = catalog().color(phone, color) if phone else None
    return draw(phone, finish)


def workbook_of(devices: list[Device], name: str) -> Workbook:
    active = []
    for each_d in devices:
        if not each_d.retired:
            active.append(each_d)
    return Workbook(
        content=workbook.build(active),
        name=name,
        phones=sum(1 for device in active if device.id),
        logins=sum(len(d.logins) for d in active),
    )


@reading_secrets()
def export(scope: int) -> Workbook:
    today = dt.datetime.now(tz=dt.UTC).date()
    return workbook_of(store.export_devices(scope), f"phones-{today.isoformat()}.xlsx")


@reading_secrets()
def add(body: DeviceFields, owner_id: int) -> int:
    with duplicate_refused():
        return store.add_device(body, owner_id)


def _require(what: str, *, found: bool) -> None:
    if not found:
        msg = f"{what} not found"
        raise NotFoundError(msg)


def _track(login_id: int, body: LoginFields, *, revive: bool) -> None:
    owner = store.owner_of_login(login_id)
    if owner is not None:
        track_login(body.service, body.username, user_id=owner, revive=revive)


class Phone:
    def __init__(
        self,
        *,
        scope: int,
        device_id: int,
        folders: StorageServiceFolders,
    ) -> None:
        self.scope = scope
        self.device_id = device_id
        self.folders = folders

    def _make_drive_folder(self, login_id: int, service: str) -> None:
        found = services().get(service)
        if found is None or not found.tracked_platform or not storage_jobs.enabled():
            return
        if store.owner_of_login(login_id) != self.folders.owner_id:
            return
        self.folders.queue_sync()

    @reading_secrets()
    def edit(self, body: DeviceFields) -> None:
        with duplicate_refused():
            found = store.update_device(self.device_id, body, self.scope)
        _require("Phone", found=found)

    def retire(self) -> None:
        _require("Phone", found=store.retire_device(self.device_id, self.scope))

    def restore(self) -> None:
        _require("Phone", found=store.restore_device(self.device_id, self.scope))

    def delete(self) -> None:
        _require("Phone", found=store.delete_device(self.device_id, self.scope))

    def add_login(self, body: LoginFields) -> LoginAdded:
        added = self._saved(body)
        self._make_drive_folder(added.id, body.service)
        return added

    @reading_secrets()
    def _saved(self, body: LoginFields) -> LoginAdded:
        with duplicate_refused():
            added = store.add_login(self.device_id, body, self.scope)
        if added is None:
            msg = "Phone not found"
            raise NotFoundError(msg)
        _track(added.id, body, revive=True)
        return LoginAdded(id=added.id, linked=added.existed)

    def assign(self, body: AssignAccount) -> LoginAdded:
        with lock_held(
            f"phones:{self.device_id}",
            settings.accounts.phone_lock_s,
        ) as held:
            if not held:
                msg = "This phone is being changed: try again"
                raise TryAgainError(msg)
            found = _assigning(body.account_id, self.scope)
            phone = store.get_device(self.device_id, self.scope)
            if found is None or phone is None:
                msg = "Account or phone not found"
                raise NotFoundError(msg)
            if phone.retired:
                msg = f"{phone.label} is retired: restore it first"
                raise ConflictError(msg)
            new = LoginFields(service=found.service, username=found.handle)
            already = phone.accounts_of(found.service).get(new.username)
            leaving = _making_room(phone, found, replace=body.replace)
            added = (
                LoginAdded(id=already.id, linked=True) if already else self._saved(new)
            )
            for login_id in leaving:
                store.remove_login(self.device_id, login_id, self.scope)
            self._make_drive_folder(added.id, found.service)
            return added

    def remove_login(self, login_id: int) -> None:
        _require(
            "Login",
            found=store.remove_login(self.device_id, login_id, self.scope),
        )

    def place(self, login_id: int, body: PlaceLogin) -> None:
        with lock_held(
            f"phones:{self.device_id}",
            settings.accounts.phone_lock_s,
        ) as held:
            if not held:
                msg = "This phone is being changed: try again"
                raise TryAgainError(msg)
            phone = store.get_device(self.device_id, self.scope)
            if phone is None:
                msg = "Account or phone not found"
                raise NotFoundError(msg)
            if phone.retired:
                msg = f"{phone.label} is retired: restore it first"
                raise ConflictError(msg)
            already = _placing(login_id, phone.logins)
            if already is not None:
                self._finish_placing(phone, already, login_id, body)
                return
            found = _placing(login_id, store.phoneless_logins(self.scope))
            if found is None:
                msg = "Account or phone not found"
                raise NotFoundError(msg)
            leaving = _making_room(phone, found, replace=body.replace)
            linked = store.link_login(self.device_id, login_id, self.scope)
            if linked is None:
                msg = "Account or phone not found"
                raise NotFoundError(msg)
            for old in leaving:
                store.remove_login(self.device_id, old, self.scope)
            if linked.inserted:
                self._make_drive_folder(login_id, linked.service)

    def _finish_placing(
        self,
        phone: Device,
        placed: Assigning,
        login_id: int,
        body: PlaceLogin,
    ) -> None:
        leaving = _making_room(phone, placed, replace=body.replace)
        for old in leaving:
            store.remove_login(self.device_id, old, self.scope)
        if leaving:
            self._make_drive_folder(login_id, placed.service)


def _making_room(phone: Device, new: Assigning, *, replace: bool) -> list[int]:
    if not new.one_per_phone:
        return []
    on_phone = phone.accounts_of(new.service)
    leaving: list[int] = []
    names: list[str] = []
    for name, login in on_phone.items():
        if name != new.handle:
            leaving.append(login.id)
            names.append(f"@{name}")
    if leaving and not replace:
        msg = f"{phone.label} already has {', '.join(names)}"
        raise ConflictError(msg)
    return leaving


class SavedLogin:
    def __init__(self, *, scope: int, login_id: int) -> None:
        self.scope = scope
        self.login_id = login_id

    @reading_secrets()
    def secret(self) -> LoginSecrets:
        found = store.secrets(self.login_id, self.scope)
        if found is None:
            msg = "Login not found"
            raise NotFoundError(msg)
        return found

    @reading_secrets()
    def edit(self, body: LoginFields) -> None:
        with duplicate_refused():
            found = store.update_login(self.login_id, body, self.scope)
        _require("Login", found=found)
        _track(self.login_id, body, revive=False)

    def restore(self) -> None:
        archived = {}
        for login in store.archived_logins(self.scope):
            archived[login.id] = login
        if self.login_id in archived and not archived[self.login_id].on:
            msg = "No phone has this account any more: add it to a phone instead"
            raise ConflictError(msg)
        found = store.restore_login(self.login_id, self.scope)
        if found is None:
            msg = "Archived login not found"
            raise NotFoundError(msg)
        owner = store.owner_of_login(self.login_id)
        if owner is not None:
            track_login(found.service, found.username, user_id=owner, revive=True)
