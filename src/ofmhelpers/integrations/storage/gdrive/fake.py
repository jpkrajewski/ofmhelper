# Copyright (C) 2026 jpkrajewski

import fcntl
import io
import threading
from contextlib import contextmanager
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path
from typing import override
lazy from collections.abc import Iterator

from PIL import Image
from pydantic import BaseModel, Field

from ofmhelpers.config import settings
from ofmhelpers.db.drive_folders.constants import drive_folders_constants
from ofmhelpers.db.drive_folders.schema import DriveFile
from ofmhelpers.integrations.storage.base import StorageClient
from ofmhelpers.integrations.storage.errors import (
    DriveAuthError,
    DriveError,
    DriveFullError,
    FolderGoneError,
    FolderTrashedError,
)
from ofmhelpers.integrations.storage.gdrive.constants import gdrive_constants
from ofmhelpers.integrations.storage.gdrive.sheets import read_xlsx
from ofmhelpers.integrations.storage.models import (
    DriveDownload,
    DriveFolder,
    DriveListing,
    DriveSheet,
    DriveStorage,
    DriveThumb,
    FolderItems,
    SheetTab,
)


class FakeItem(BaseModel):
    id: str
    name: str
    mime_type: str = drive_folders_constants().folder_mime
    parents: list[str] = Field(default_factory=list)
    owner: str = gdrive_constants().default_owner
    created: int = 0
    created_time: datetime = Field(default_factory=lambda: datetime.now(UTC))
    trashed: bool = False
    has_thumbnail: bool = False
    editors: list[str] = Field(default_factory=list)
    sheet: DriveSheet | None = None
    size: int | None = None


class FakeDriveState(BaseModel):
    items: dict[str, FakeItem] = Field(default_factory=dict)
    shared: list[str] = Field(default_factory=list)
    next_id: int = 1
    calls: list[str] = Field(default_factory=list)
    fail_on: list[str] = Field(default_factory=list)
    storage_used: int = 0
    storage_limit: int | None = None
    refused: list[str] = Field(default_factory=list)


@lru_cache(maxsize=1)
def _thumb_jpeg() -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (32, 32), "teal").save(out, "JPEG")
    return out.getvalue()


class FakeDrive(StorageClient):
    def __init__(self, state_dir: str | Path | None = None) -> None:
        self._path = (
            Path(state_dir) / gdrive_constants().state_file if state_dir else None
        )
        self._memory = FakeDriveState()
        self._lock = threading.Lock()

    @contextmanager
    def _state(self, call: str | None = None) -> Iterator[FakeDriveState]:
        with self._lock:
            if self._path is None:
                if call:
                    self._memory.calls.append(call)
                yield self._memory
                return
            self._path.parent.mkdir(parents=True, exist_ok=True)
            with self._path.open("a+", encoding="utf-8") as fh:
                fcntl.flock(fh, fcntl.LOCK_EX)
                fh.seek(0)
                raw = fh.read()
                state = (
                    FakeDriveState.model_validate_json(raw) if raw else FakeDriveState()
                )
                if call:
                    state.calls.append(call)
                yield state
                fh.seek(0)
                fh.truncate()
                fh.write(state.model_dump_json())

    @staticmethod
    def _new(  # noqa: PLR0913
        state: FakeDriveState,
        name: str,
        parents: list[str],
        owner: str,
        mime_type: str = drive_folders_constants().folder_mime,
        *,
        has_thumbnail: bool = False,
        created_time: datetime | None = None,
        size: int | None = None,
        sheet: DriveSheet | None = None,
    ) -> FakeItem:
        number = state.next_id
        state.next_id += 1
        item = FakeItem(
            id=f"fake{number:08d}",
            created=number,
            name=name,
            parents=parents,
            owner=owner,
            mime_type=mime_type,
            has_thumbnail=has_thumbnail,
            created_time=created_time or datetime.now(UTC),
            size=size,
            sheet=sheet,
        )
        state.items[item.id] = item
        return item

    @staticmethod
    def _chain(state: FakeDriveState, item_id: str) -> Iterator[FakeItem | None]:
        seen: set[str] = set()
        current: str | None = item_id
        while current is not None and current not in seen:
            seen.add(current)
            item = state.items.get(current)
            yield item
            if item is None:
                return
            current = item.parents[0] if item.parents else None

    def _visible(self, state: FakeDriveState, item_id: str) -> FakeItem | None:
        chain = list(self._chain(state, item_id))
        if any(i is None or i.trashed for i in chain):
            return None
        if not any(i is not None and i.id in state.shared for i in chain):
            return None
        return state.items[item_id]

    def _live(self, state: FakeDriveState, item_id: str, what: str) -> FakeItem:
        item = self._visible(state, item_id)
        if item is None:
            msg = f"{what}: not found, or not shared with the bot"
            raise FolderGoneError(msg)
        return item

    @staticmethod
    def _as_file(item: FakeItem) -> DriveFile:
        return DriveFile.model_validate(
            {
                "id": item.id,
                "name": item.name,
                "mimeType": item.mime_type,
                "hasThumbnail": item.has_thumbnail,
                "createdTime": item.created_time,
                "parents": list(item.parents),
                "thumbnailLink": (
                    f"fake://thumb/{item.id}=s220" if item.has_thumbnail else ""
                ),
                "ownedByMe": item.owner == gdrive_constants().fake_bot_email,
                "size": item.size,
            },
        )

    @override
    def folder(self, folder_id: str) -> DriveFolder:
        with self._state("folder") as state:
            chain = list(self._chain(state, folder_id))
            shared = any(i is not None and i.id in state.shared for i in chain)
            if any(i is None for i in chain) or not shared:
                msg = f"Folder {folder_id}: not found, or not shared with the bot"
                raise FolderGoneError(msg)
            item = state.items[folder_id]
            if item.trashed or item.mime_type != drive_folders_constants().folder_mime:
                msg = f"Folder {folder_id} is trashed or not a folder"
                raise FolderTrashedError(msg)
            return DriveFolder(id=item.id, name=item.name, parents=list(item.parents))

    @override
    def children(
        self,
        parent_id: str,
        *,
        folders_only: bool = False,
    ) -> list[DriveFile]:
        with self._state("children") as state:
            chain = list(self._chain(state, parent_id))
            if any(i is None for i in chain) or not any(
                i is not None and i.id in state.shared for i in chain
            ):
                msg = (
                    f"Listing folder {parent_id}: not found, or not shared with the bot"
                )
                raise FolderGoneError(msg)
            found = []
            for item in state.items.values():
                if (
                    parent_id in item.parents
                    and not item.trashed
                    and (
                        not folders_only
                        or item.mime_type == drive_folders_constants().folder_mime
                    )
                ):
                    found.append(item)
            found.sort(
                key=lambda found_item_item: found_item_item.created,
                reverse=True,
            )
            _as_file_results: list[DriveFile] = []
            for found_item in found:
                _as_file_results.append(self._as_file(found_item))
            return _as_file_results

    @override
    def children_of(self, parent_ids: list[str]) -> DriveListing:
        if not parent_ids:
            return DriveListing()
        listed = {}
        for parent_id in parent_ids:
            listed[parent_id] = self.children(parent_id)
        folders = []
        for listed_item, listed_items in listed.items():
            folders.append(
                FolderItems(folder_id=listed_item, items=listed_items),
            )
        found = DriveListing(
            folders=folders,
        )
        with self._state() as state:
            del state.calls[-len(parent_ids) :]
            state.calls.append("children_of")
        return found

    @override
    def find_folder(self, parent_id: str, name: str) -> DriveFolder | None:
        with self._state("find") as state:
            self._live(state, parent_id, f"Finding {name!r}")
            found = []
            for item in state.items.values():
                if (
                    parent_id in item.parents
                    and item.name == name
                    and item.mime_type == drive_folders_constants().folder_mime
                    and not item.trashed
                ):
                    found.append(item)
            if not found:
                return None
            oldest = min(found, key=lambda found_item_item: found_item_item.created)
            return DriveFolder(id=oldest.id, name=oldest.name)

    @override
    def create_folder(
        self,
        parent_id: str,
        name: str,
        *,
        owner: str = gdrive_constants().fake_bot_email,
    ) -> DriveFolder:
        with self._state("create") as state:
            if name in state.fail_on:
                msg = f"Creating {name!r}: Drive refused (fake outage)"
                raise DriveError(msg)
            self._live(state, parent_id, f"Creating {name!r}")
            made = self._new(state, name=name, parents=[parent_id], owner=owner)
            return DriveFolder(id=made.id, name=made.name)

    @override
    def ensure_folder(self, parent_id: str, name: str) -> DriveFolder:
        return self.find_folder(parent_id, name) or self.create_folder(parent_id, name)

    @override
    def rename(self, folder_id: str, name: str) -> DriveFolder:
        with self._state("rename") as state:
            item = self._live(state, folder_id, f"Renaming {folder_id} to {name!r}")
            item.name = name
            return DriveFolder(id=item.id, name=item.name)

    @override
    def file(self, file_id: str) -> DriveFile:
        with self._state("file") as state:
            return self._as_file(self._live(state, file_id, f"File {file_id}"))

    @override
    def find_file(self, parent_id: str, name: str) -> DriveFile | None:
        with self._state("find_file") as state:
            self._live(state, parent_id, f"Finding {name!r}")
            found = []
            for item in state.items.values():
                if (
                    parent_id in item.parents
                    and item.name == name
                    and item.mime_type != drive_folders_constants().folder_mime
                    and not item.trashed
                ):
                    found.append(item)
            if not found:
                return None
            return self._as_file(
                min(found, key=lambda found_item_item: found_item_item.created),
            )

    @override
    def find_sheet(self, parent_id: str, name: str) -> DriveFile | None:
        return self.find_file(parent_id, name)

    @override
    def create_sheet(
        self,
        parent_id: str,
        name: str,
        content: bytes,
        *,
        owner: str = gdrive_constants().uploader,
    ) -> DriveFile:
        with self._state("create_sheet") as state:
            self._live(state, parent_id, f"Making the sheet {name!r}")
            made = self._new(
                state,
                name=name,
                mime_type=gdrive_constants().models_sheet_mime,
                parents=[parent_id],
                owner=owner,
                sheet=read_xlsx(content),
            )
            return self._as_file(made)

    @override
    def sheet(self, file_id: str) -> DriveSheet:
        with self._state("sheet") as state:
            item = self._live(state, file_id, f"Sheet {file_id}")
            if item.sheet is None:
                msg = (
                    f"Sheet {file_id}: Drive refused "
                    f"(Export only supports Docs Editors files.)"
                )
                raise DriveError(msg)
            return item.sheet

    @override
    def storage(self) -> DriveStorage:
        with self._state("storage") as state:
            return DriveStorage(usage=state.storage_used, limit=state.storage_limit)

    def set_storage(self, limit: int | None, used: int = 0) -> None:
        with self._state() as state:
            state.storage_limit = limit
            state.storage_used = used

    @override
    def thumbnail(self, item: DriveFile, px: int) -> DriveThumb | None:
        with self._state("thumbnail"):
            if not item.thumbnail_link:
                return None
            return DriveThumb(content=_thumb_jpeg(), media_type="image/jpeg")

    @override
    def download(self, file_id: str) -> DriveDownload:
        item = self.file(file_id)
        return DriveDownload(content=b"", name=item.name)

    @override
    def upload(
        self,
        parent_id: str,
        path: Path,
        name: str,
        mime_type: str,
        *,
        owner: str = gdrive_constants().uploader,
    ) -> DriveFile:
        size = path.stat().st_size
        with self._state("upload") as state:
            if name in state.fail_on:
                msg = f"Uploading {name!r}: Drive refused (fake outage)"
                raise DriveError(msg)
            limit = state.storage_limit
            if limit is not None and state.storage_used + size > limit:
                msg = (
                    f"Uploading {name!r}: Drive refused (The user's Drive storage"
                    " quota has been exceeded.)"
                )
                raise DriveFullError(msg)
            state.storage_used += size
            parent = self._live(state, parent_id, f"Uploading {name!r}")
            if parent.mime_type != drive_folders_constants().folder_mime:
                msg = f"Uploading {name!r}: {parent_id} is not a folder"
                raise DriveError(msg)
            made = self._new(
                state,
                name=name,
                mime_type=mime_type,
                parents=[parent_id],
                owner=owner,
                size=size,
            )
            return self._as_file(made)

    @override
    def web_url(self, item_id: str) -> str:
        return gdrive_constants().folder_url.format(item_id)

    def seed_folder(
        self,
        name: str,
        parent: str | None = None,
        *,
        owner: str = gdrive_constants().default_owner,
        item_id: str | None = None,
        shared: bool = False,
    ) -> str:
        with self._state() as state:
            if item_id is not None and item_id in state.items:
                return item_id
            made = self._new(
                state,
                name=name,
                parents=[parent] if parent else [],
                owner=owner,
            )
            if item_id is not None:
                del state.items[made.id]
                made.id = item_id
                state.items[item_id] = made
            if shared:
                state.shared.append(made.id)
            return made.id

    def add_file(  # noqa: PLR0913
        self,
        parent: str,
        name: str,
        mime_type: str = "image/jpeg",
        *,
        owner: str = gdrive_constants().default_owner,
        thumbnail: bool = False,
        created: datetime | None = None,
        size: int | None = None,
    ) -> str:
        with self._state() as state:
            return self._new(
                state,
                name=name,
                mime_type=mime_type,
                parents=[parent],
                owner=owner,
                has_thumbnail=thumbnail,
                created_time=created or datetime.now(UTC),
                size=size,
            ).id

    def add_sheet(
        self,
        parent: str,
        name: str,
        tabs: list[SheetTab],
        *,
        owner: str = gdrive_constants().default_owner,
    ) -> str:
        with self._state() as state:
            content = DriveSheet(tabs=tabs)
            for item in state.items.values():
                if parent in item.parents and item.name == name and item.sheet:
                    item.sheet = content
                    return item.id
            return self._new(
                state,
                name=name,
                mime_type=gdrive_constants().models_sheet_mime,
                parents=[parent],
                owner=owner,
                sheet=content,
            ).id

    @override
    def trash_file(self, item_id: str) -> None:
        with self._state("trash_file") as state:
            self._live(state, item_id, f"File {item_id}").trashed = True
            self._trash_below(state, item_id)

    @staticmethod
    def _trash_below(state: FakeDriveState, item_id: str) -> None:
        waiting = [item_id]
        while waiting:
            parent = waiting.pop()
            for item in state.items.values():
                if parent in item.parents and not item.trashed:
                    item.trashed = True
                    waiting.append(item.id)

    def trash(self, item_id: str) -> None:
        with self._state() as state:
            state.items[item_id].trashed = True
            self._trash_below(state, item_id)

    def delete(self, item_id: str) -> None:
        with self._state() as state:
            del state.items[item_id]

    def move(self, item_id: str, parent: str) -> None:
        with self._state() as state:
            state.items[item_id].parents = [parent]

    def rename_by_hand(self, item_id: str, name: str) -> None:
        with self._state() as state:
            state.items[item_id].name = name

    def share(self, item_id: str) -> None:
        with self._state() as state:
            if item_id not in state.shared:
                state.shared.append(item_id)

    def unshare(self, item_id: str) -> None:
        with self._state() as state:
            shared_2 = []
            for shared_item in state.shared:
                if shared_item != item_id:
                    shared_2.append(shared_item)
            state.shared = shared_2

    def fail_on(self, names: list[str]) -> None:
        with self._state() as state:
            state.fail_on = list(names)

    def refuse_sign_in(self, email: str) -> None:
        with self._state() as state:
            if email not in state.refused:
                state.refused.append(email)

    def check_sign_in(self, email: str) -> None:
        with self._state() as state:
            if email in state.refused:
                raise DriveAuthError

    def named(self, name: str, parent: str) -> list[str]:
        with self._state() as state:
            found = []
            for item in state.items.values():
                if item.name == name and parent in item.parents and not item.trashed:
                    found.append(item)
            items_2: list[str] = []
            for found_item in sorted(
                found,
                key=lambda found_item_item: found_item_item.created,
            ):
                items_2.append(found_item.id)
            return items_2

    def names_in(self, parent: str) -> list[str]:
        with self._state() as state:
            found = []
            for item in state.items.values():
                if parent in item.parents and not item.trashed:
                    found.append(item)
            names_2: list[str] = []
            for found_item in sorted(
                found,
                key=lambda found_item_item: found_item_item.created,
            ):
                names_2.append(found_item.name)
            return names_2

    def item(self, item_id: str) -> FakeItem | None:
        with self._state() as state:
            found = state.items.get(item_id)
            return found.model_copy() if found else None

    @property
    def calls(self) -> list[str]:
        with self._state() as state:
            return list(state.calls)

    @property
    def writes(self) -> list[str]:
        items_2: list[str] = []
        for call_item in self.calls:
            if call_item in gdrive_constants().writes:
                items_2.append(call_item)
        return items_2

    def clear_calls(self) -> None:
        with self._state() as state:
            state.calls.clear()


@lru_cache(maxsize=4)
def _fake_drive(state_dir: str, root_id: str) -> FakeDrive:
    drive = FakeDrive(state_dir or None)
    if root_id:
        drive.seed_folder("ALL ACCOUNTS", item_id=root_id, shared=True)
    return drive


def fake_drive() -> FakeDrive:
    return _fake_drive(settings.infra.fakes_dir, settings.gdrive.root_folder_id)


class FakePersonDrive(StorageClient):
    def __init__(self, drive: FakeDrive, email: str) -> None:
        self._drive = drive
        self.email = email
        self.my_drive = f"mydrive-{email}"

    def _me(self) -> FakeDrive:
        self._drive.check_sign_in(self.email)
        return self._drive

    def _id(self, item_id: str) -> str:
        if item_id != "root":
            return item_id
        if self._drive.item(self.my_drive) is None:
            self._drive.seed_folder(
                "My Drive",
                item_id=self.my_drive,
                owner=self.email,
                shared=True,
            )
        return self.my_drive

    @override
    def folder(self, folder_id: str) -> DriveFolder:
        return self._me().folder(self._id(folder_id))

    @override
    def children(
        self,
        parent_id: str,
        *,
        folders_only: bool = False,
    ) -> list[DriveFile]:
        return self._me().children(self._id(parent_id), folders_only=folders_only)

    @override
    def children_of(self, parent_ids: list[str]) -> DriveListing:
        _id_results = []
        for parent_id_item in parent_ids:
            _id_results.append(self._id(parent_id_item))
        return self._me().children_of(_id_results)

    @override
    def find_folder(self, parent_id: str, name: str) -> DriveFolder | None:
        return self._me().find_folder(self._id(parent_id), name)

    @override
    def create_folder(self, parent_id: str, name: str) -> DriveFolder:
        return self._me().create_folder(self._id(parent_id), name, owner=self.email)

    @override
    def ensure_folder(self, parent_id: str, name: str) -> DriveFolder:
        return self.find_folder(parent_id, name) or self.create_folder(parent_id, name)

    @override
    def rename(self, folder_id: str, name: str) -> DriveFolder:
        return self._me().rename(folder_id, name)

    @override
    def file(self, file_id: str) -> DriveFile:
        return self._me().file(file_id)

    @override
    def find_file(self, parent_id: str, name: str) -> DriveFile | None:
        return self._me().find_file(self._id(parent_id), name)

    @override
    def sheet(self, file_id: str) -> DriveSheet:
        return self._me().sheet(file_id)

    @override
    def find_sheet(self, parent_id: str, name: str) -> DriveFile | None:
        return self._me().find_sheet(self._id(parent_id), name)

    @override
    def create_sheet(self, parent_id: str, name: str, content: bytes) -> DriveFile:
        return self._me().create_sheet(
            self._id(parent_id),
            name,
            content,
            owner=self.email,
        )

    @override
    def thumbnail(self, item: DriveFile, px: int) -> DriveThumb | None:
        return self._me().thumbnail(item, px)

    @override
    def download(self, file_id: str) -> DriveDownload:
        return self._me().download(self._id(file_id))

    @override
    def storage(self) -> DriveStorage:
        return self._me().storage()

    @override
    def upload(
        self,
        parent_id: str,
        path: Path,
        name: str,
        mime_type: str,
    ) -> DriveFile:
        return self._me().upload(
            self._id(parent_id),
            path,
            name,
            mime_type,
            owner=self.email,
        )

    @override
    def web_url(self, item_id: str) -> str:
        return self._me().web_url(item_id)

    @override
    def trash_file(self, item_id: str) -> None:
        self._me().trash_file(item_id)


def fake_person(refresh_token: str) -> FakePersonDrive:
    return FakePersonDrive(fake_drive(), refresh_token.removeprefix("fake-refresh:"))
