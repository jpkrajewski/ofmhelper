# Copyright (C) 2026 jpkrajewski

from functools import lru_cache
from types import MappingProxyType
lazy from contextlib import AbstractContextManager

from ofmhelpers.db.devices.store import list_devices, phoneless_logins
from ofmhelpers.db.drive_folders.constants import drive_folders_constants
from ofmhelpers.db.drive_folders.models import DriveTarget
from ofmhelpers.db.drive_folders.repository import DriveFolderRepository
from ofmhelpers.db.drive_folders.schema import (
    AccountScan,
    StoredFolder,
    StoredFolders,
    VaFolder,
)
from ofmhelpers.db.users.store import list_users
lazy from ofmhelpers.db.drive_folders.schema import PostedSeen
lazy from ofmhelpers.db.users.schema import User


@lru_cache(maxsize=1)
def _repository() -> DriveFolderRepository:
    return DriveFolderRepository()


def targets(owner: int | None = None) -> list[DriveTarget]:
    found: dict[int, DriveTarget] = {}
    for device in list_devices(owner):
        if device.retired:
            continue
        for login in device.logins:
            if (
                login.service == drive_folders_constants().service
                and login.id not in found
            ):
                found[login.id] = DriveTarget(
                    login_id=login.id,
                    handle=login.username,
                    user_id=device.user_id,
                    device=device,
                    followers=login.tracked_followers,
                    tracked_account_id=login.tracked_account_id,
                )
    return _by_followers(list(found.values()))


def _by_followers(targets: list[DriveTarget]) -> list[DriveTarget]:
    return sorted(
        targets,
        key=lambda target: (target.followers is None, -(target.followers or 0)),
    )


def phoneless_targets(owner: int) -> list[DriveTarget]:
    found: list[DriveTarget] = []
    for login in phoneless_logins(owner):
        if login.service != drive_folders_constants().service:
            continue
        target = DriveTarget(
            login_id=login.id,
            handle=login.username,
            user_id=owner,
            device=None,
            followers=login.tracked_followers,
            tracked_account_id=login.tracked_account_id,
        )
        found.append(target)
    return _by_followers(found)


def board_targets(owner: int) -> list[DriveTarget]:
    return targets(owner) + phoneless_targets(owner)


def _root_folder_ids() -> MappingProxyType[int, str]:
    roots: dict[int, str] = {}
    for user in list_users():
        if user.drive_root_id:
            roots[user.id] = user.drive_root_id
    return MappingProxyType(roots)


def account_folders() -> StoredFolders:
    roots = _root_folder_ids()
    owners: dict[int, int] = {}
    for on_phone in targets():
        owners[on_phone.login_id] = on_phone.user_id
    for rooted in roots:
        for target in phoneless_targets(rooted):
            owners[target.login_id] = rooted
    rows = _repository().account_folders(sorted(set(roots.values())))
    found: dict[int, StoredFolder] = {}
    for row in rows:
        owner = owners.get(row.login_id)
        if owner is not None and roots.get(owner) == row.root_folder_id:
            found[row.login_id] = row
    return StoredFolders(folders=list(found.values()))


def va_folders(vas: list[User], *, any_root: bool = False) -> list[VaFolder]:
    if not vas:
        return []
    roots = _root_folder_ids()
    owner_of = {}
    for vas_item in vas:
        owner_of[vas_item.id] = vas_item.owner_id
    return [
        f
        for f in _repository().va_folders(sorted(owner_of))
        if (owner := owner_of.get(f.user_id)) is not None
        and (any_root or roots.get(owner) == f.root_folder_id)
    ]


def save_va_folder(folder: VaFolder) -> bool:
    return _repository().save_va_folder(folder)


def save_account_folder(login_id: int, folder_id: str, name: str, root: str) -> bool:
    return _repository().save_account_folder(login_id, folder_id, name, root)


def forget_account_folder(login_id: int) -> None:
    _repository().forget_account_folder(login_id)


def save_posted_folder(login_id: int, folder_id: str) -> None:
    _repository().save_posted_folder(login_id, folder_id)


def forget_posted_folder(login_id: int) -> None:
    _repository().save_posted_folder(login_id, None)


def record_posted(seen: list[PostedSeen], seen_at: float) -> int | None:
    return _repository().record_posted(seen, seen_at)


def save_scans(scans: dict[int, AccountScan], at: float) -> None:
    mapping = {}
    for k, v in scans.items():
        mapping[k] = v.model_dump(mode="json", by_alias=True)
    _repository().save_scans(
        mapping,
        at,
    )


def sync_lock() -> AbstractContextManager[bool]:
    return _repository().sync_lock()
