# Copyright (C) 2026 jpkrajewski

import time
from contextlib import contextmanager
lazy from collections.abc import Iterator

from sqlalchemy import case, delete, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError

from ofmhelpers.db.cached_repository import CachedRepository, cached, invalidates_cache
from ofmhelpers.db.drive_folders.constants import drive_folders_constants
from ofmhelpers.db.drive_folders.schema import PostedSeen, StoredFolder, VaFolder
from ofmhelpers.db.models import (
    DriveAccountFolderRow,
    DrivePostedFileRow,
    DriveVaFolderRow,
)
from ofmhelpers.db.session import session_scope
lazy from ofmhelpers.db.documents.drive_folders import AccountScan


def _parent_gone(exc: IntegrityError, constraints: tuple[str, ...]) -> bool:
    text = str(exc.orig)
    return any(name in text for name in constraints)


def _stored(row: DriveAccountFolderRow) -> StoredFolder:
    return StoredFolder(
        login_id=row.login_id,
        folder_id=row.folder_id,
        name=row.name,
        root_folder_id=row.root_folder_id or "",
        posted_folder_id=row.posted_folder_id,
        scan=row.scan,
        scanned_at=row.scanned_at,
    )


class DriveFolderRepository(CachedRepository):
    cache_namespace = "drive_folder"
    cache_depends_on = ("device",)

    @cached
    def account_folders(self, roots: list[str]) -> list[StoredFolder]:
        with session_scope() as s:
            rows = (
                s.execute(
                    select(DriveAccountFolderRow).where(
                        DriveAccountFolderRow.root_folder_id.in_(roots),
                    ),
                )
                .scalars()
                .all()
            )
            _storeds: list[StoredFolder] = []
            for row in rows:
                _storeds.append(_stored(row))
            return _storeds

    @cached
    def va_folders(self, user_ids: list[int]) -> list[VaFolder]:
        with session_scope() as s:
            rows = (
                s.execute(
                    select(DriveVaFolderRow).where(
                        DriveVaFolderRow.user_id.in_(user_ids),
                    ),
                )
                .scalars()
                .all()
            )
            va_folders_2: list[VaFolder] = []
            for row in rows:
                va_folders_2.append(VaFolder.model_validate(row, from_attributes=True))
            return va_folders_2

    @invalidates_cache
    def save_va_folder(self, folder: VaFolder) -> bool:
        values = {
            "folder_id": folder.folder_id,
            "name": folder.name,
            "root_folder_id": folder.root_folder_id,
            "updated_at": func.now(),
        }
        try:
            with session_scope() as s:
                s.execute(
                    insert(DriveVaFolderRow)
                    .values(user_id=folder.user_id, **values)
                    .on_conflict_do_update(index_elements=["user_id"], set_=values),
                )
        except IntegrityError as exc:  # silent: the VA is gone, the caller logs it
            if not _parent_gone(exc, drive_folders_constants().va_fk):
                raise
            return False
        return True

    @contextmanager
    def sync_lock(self) -> Iterator[bool]:
        with session_scope() as s:
            held = bool(
                s.execute(
                    select(
                        func.pg_try_advisory_lock(
                            drive_folders_constants().sync_lock_key,
                        ),
                    ),
                ).scalar(),
            )
            try:
                yield held
            finally:
                if held:
                    s.execute(
                        select(
                            func.pg_advisory_unlock(
                                drive_folders_constants().sync_lock_key,
                            ),
                        ),
                    )

    @invalidates_cache
    def save_account_folder(
        self,
        login_id: int,
        folder_id: str,
        name: str,
        root: str,
    ) -> bool:
        values = {
            "folder_id": folder_id,
            "name": name,
            "root_folder_id": root,
            "updated_at": time.time(),
        }
        same = DriveAccountFolderRow.folder_id == folder_id
        kept_posted = case((same, DriveAccountFolderRow.posted_folder_id), else_=None)
        try:
            with session_scope() as s:
                s.execute(
                    insert(DriveAccountFolderRow)
                    .values(login_id=login_id, **values)
                    .on_conflict_do_update(
                        index_elements=["login_id"],
                        set_={
                            **values,
                            "posted_folder_id": kept_posted,
                        },
                    ),
                )
        except IntegrityError as exc:  # silent: the login is gone, the caller logs it
            if not _parent_gone(exc, drive_folders_constants().login_fk):
                raise
            return False
        return True

    @invalidates_cache
    def save_scans(self, scans: dict[int, AccountScan], scanned_at: float) -> None:
        if not scans:
            return
        with session_scope() as session:
            items = []
            for login_id, scan in scans.items():
                items.append(
                    {"login_id": login_id, "scan": scan, "scanned_at": scanned_at},
                )
            session.execute(
                update(DriveAccountFolderRow),
                items,
            )

    @invalidates_cache
    def forget_account_folder(self, login_id: int) -> None:
        with session_scope() as s:
            s.execute(
                delete(DriveAccountFolderRow).where(
                    DriveAccountFolderRow.login_id == login_id,
                ),
            )

    @invalidates_cache
    def save_posted_folder(self, login_id: int, folder_id: str | None) -> None:
        with session_scope() as s:
            s.execute(
                update(DriveAccountFolderRow)
                .where(DriveAccountFolderRow.login_id == login_id)
                .values(posted_folder_id=folder_id, updated_at=time.time()),
            )

    @invalidates_cache
    def record_posted(self, seen: list[PostedSeen], seen_at: float) -> int | None:
        rows = []
        for folder in seen:
            for file in folder.files:
                rows.append(
                    {
                        "file_id": file.id,
                        "login_id": folder.login_id,
                        "folder_id": folder.folder_id,
                        "name": file.name[:512],
                        "kind": file.kind,
                        "first_seen_at": seen_at,
                    },
                )
        if not rows:
            return 0
        try:
            with session_scope() as s:
                added = s.execute(
                    insert(DrivePostedFileRow)
                    .values(rows)
                    .on_conflict_do_nothing(index_elements=["file_id"])
                    .returning(DrivePostedFileRow.file_id),
                ).all()
        except IntegrityError as exc:  # silent: the login is gone, the caller logs it
            if not _parent_gone(exc, drive_folders_constants().login_fk):
                raise
            return None
        return len(added)
