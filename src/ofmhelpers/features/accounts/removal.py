# Copyright (C) 2026 jpkrajewski

import logging
lazy from collections.abc import Callable

from ofmhelpers.db.devices import store as devices
from ofmhelpers.db.tracked_accounts.store import untrack
lazy from ofmhelpers.db.devices.models import Device, DeviceLogin
lazy from ofmhelpers.features.storage.service import StorageServiceFolders

logger = logging.getLogger(__name__)


def _unique(
    phones: list[Device],
    wanted: Callable[[Device, DeviceLogin], bool],
) -> list[DeviceLogin]:
    seen: dict[int, DeviceLogin] = {}
    for phone in phones:
        for login in phone.logins:
            if wanted(phone, login):
                seen.setdefault(login.id, login)
    return list(seen.values())


def remove_accounts(
    account_ids: list[int],
    owner: int,
    folders: StorageServiceFolders,
) -> int:
    wanted = set(account_ids)
    logins = _unique(
        devices.list_devices(owner),
        lambda _phone, login: login.tracked_account_id in wanted,
    )
    ids = [x.id for x in logins]
    folders.trash_folders(ids)
    for login in devices.phoneless_logins(owner):
        if login.tracked_account_id not in wanted:
            continue
        ids.append(login.id)
    devices.archive_logins(ids, owner)
    logger.info("removed accounts %s everywhere (logins %s)", sorted(wanted), ids)
    return untrack(account_ids, owner)
