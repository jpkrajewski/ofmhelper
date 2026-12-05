# Copyright (C) 2026 jpkrajewski

import logging
from collections import defaultdict

from ofmhelpers.db.devices import store as devices
from ofmhelpers.db.drive_folders import store as drive_folders
from ofmhelpers.db.drive_folders.schema import SyncReport, UploadStatus
from ofmhelpers.db.drive_uploads import store as uploads
from ofmhelpers.db.users import store as users
from ofmhelpers.db.users.schema import Role
from ofmhelpers.features.storage.client import read_live, saved_storage, storage_of
from ofmhelpers.features.storage.folders import enabled
from ofmhelpers.features.storage.models import (
    BinMove,
    Moved,
    StorageUsage,
    VaTarget,
    _OwnerTargets,
)
lazy from ofmhelpers.db.drive_folders.models import DriveTarget
lazy from ofmhelpers.features.storage.uploads import Folder

__all__ = ["enabled", "queue_sync", "run_bin", "run_scan", "sync", "upload_files"]

logger = logging.getLogger(__name__)


def _by_owner(targets: list[DriveTarget]) -> list[_OwnerTargets]:
    grouped: dict[int, list[DriveTarget]] = defaultdict(list)
    for target in targets:
        grouped[target.user_id].append(target)
    __owner_targets_list: list[_OwnerTargets] = []
    for u, t in grouped.items():
        __owner_targets_list.append(_OwnerTargets(user_id=u, targets=t))
    return __owner_targets_list


def _va_owners(owner: int | None) -> list[int]:
    found = set()
    for user in users.list_users():
        if user.role == Role.VA and user.active and user.owner_id is not None:
            found.add(user.owner_id)
    return sorted(found if owner is None else found & {owner})


def _owners(owner: int | None) -> list[_OwnerTargets]:
    found = _by_owner(drive_folders.targets(owner))
    seen = set()
    for found_item in found:
        seen.add(found_item.user_id)
    __owner_targets_list = []
    for user_id in _va_owners(owner):
        if user_id not in seen:
            __owner_targets_list.append(_OwnerTargets(user_id=user_id, targets=[]))
    return found + __owner_targets_list


def sync(owner: int | None = None) -> SyncReport:
    report = SyncReport()
    if read_live():
        logger.info("drive: live-read mode, sweep skipped (no writes to live)")
        return report
    with drive_folders.sync_lock() as held:
        if not held:
            report.busy = True
            return report
        for found in _owners(owner):
            storage = storage_of(found.user_id, interactive=False)
            storage.uploads.folders.sync_owner(found.targets, report)
    logger.info(
        "drive: synced -- %d created, %d found, %d renamed, %d POSTED folders,"
        " %d newly posted, %d not connected, %d failed",
        len(report.created),
        len(report.adopted),
        len(report.renamed),
        len(report.posted_folders),
        report.newly_posted,
        len(report.not_connected),
        len(report.failed),
    )
    return report


def queue_sync(owner: int) -> None:
    saved_storage(owner).uploads.folders.queue_sync()


def run_scan(user_id: int, job_id: str) -> StorageUsage:
    usage = storage_of(user_id, interactive=False).recycle_bin.scan()
    logger.info(
        "storage scan %s of %s: %s account folders",
        job_id,
        user_id,
        len(usage.folders),
    )
    return usage


def run_bin(
    user_id: int,
    job_id: str,
    part: str,
    folder_id: str | None = None,
) -> Moved:
    move = BinMove.model_validate({"part": part, "folder_id": folder_id})
    recycle_bin = storage_of(user_id, interactive=False).recycle_bin
    moved = recycle_bin.move(move.part, move.folder_id)
    logger.info(
        "storage move %s of %s: %s items, %s bytes of %s to the bin",
        job_id,
        user_id,
        moved.items,
        moved.bytes,
        moved.part,
    )
    return moved


def _va_target(va_id: int) -> VaTarget | None:
    user = users.get_user(va_id)
    if user is None or user.owner_id is None:
        return None
    folder = next(iter(drive_folders.va_folders([user])), None)
    return VaTarget(owner_id=user.owner_id, folder=folder) if folder else None


def upload_files(upload_ids: list[int]) -> None:
    folders = drive_folders.account_folders()
    for upload_id in upload_ids:
        found = uploads.get(upload_id)
        if found is None or found.status != UploadStatus.QUEUED:
            continue
        upload = found
        uploader = uploads.uploader(upload_id)
        if uploader is None:
            logger.warning("drive upload %s has no uploader: skipped", upload_id)
            continue
        constants = saved_storage(uploader).uploads.constants
        owner_id: int | None = None
        folder: Folder | None = None
        if upload.va_id is not None:
            if (target := _va_target(upload.va_id)) is not None:
                owner_id, folder = target.owner_id, target.folder
        elif upload.login_id is not None:
            folder = folders.get(upload.login_id)
            owner_id = devices.owner_of_login(upload.login_id) if folder else None
        if folder is None or owner_id is None:
            uploads.finish(
                upload_id,
                error=constants.upload_folder_gone.format(page=constants.drive_page),
            )
            continue
        try:
            storage_of(owner_id, interactive=False).uploads.upload(upload, folder)
        except Exception as exc:
            logger.warning("drive upload %s failed", upload_id, exc_info=True)
            uploads.finish(upload_id, error=constants.upload_failed.format(reason=exc))
