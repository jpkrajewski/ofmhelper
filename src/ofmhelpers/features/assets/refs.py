# Copyright (C) 2026 jpkrajewski

import heapq
import logging
import os
import threading
from functools import lru_cache
from pathlib import Path

from pydantic import BaseModel

from ofmhelpers.config import settings
from ofmhelpers.db.downloads import store as downloads
from ofmhelpers.features.assets import ref_usage, store
from ofmhelpers.features.assets.constants import assets_constants
from ofmhelpers.features.assets.ref_schema import (
    MissingRefs,
    RefEntry,
    RestorableRef,
    StoredRef,
    StoredRefs,
)
from ofmhelpers.features.assets.store import in_asset_root, strip_asset_hash_prefix
from ofmhelpers.features.kinds import FileKind
from ofmhelpers.features.previews.render import (
    PREVIEW_ERRORS,
    ImageThumbWriter,
    write_atomic,
    write_video_thumb,
)
from ofmhelpers.features.refusals import ForbiddenError, NotFoundError

logger = logging.getLogger(__name__)


class StoredFile(BaseModel):
    path: str
    mtime: float


def thumbs_dir() -> Path:
    return store.assets_root() / ".thumbs"


def _entry(file: StoredFile, used_at: float | None = None) -> RefEntry:
    name = Path(file.path).name
    return RefEntry(
        path=file.path,
        name=strip_asset_hash_prefix(name),
        kind=FileKind.from_ext(name),
        mtime=file.mtime,
        used_at=used_at,
    )


def stored_files(root: Path, kind: FileKind | None) -> list[StoredFile]:
    found: list[StoredFile] = []
    thumbs = thumbs_dir()
    for dirpath, dirnames, filenames in os.walk(root):
        items = []
        for dirname in dirnames:
            if (
                Path(dirpath, dirname) != thumbs
                and dirname != assets_constants().edit_staging
                and in_asset_root(root, Path(dirpath, dirname, "_"))
            ):
                items.append(dirname)
        dirnames[:] = items
        for name in filenames:
            if kind and FileKind.from_ext(name) != kind:
                continue
            path = Path(dirpath, name)
            try:
                found.append(StoredFile(path=str(path), mtime=path.stat().st_mtime))
            except OSError:  # silent: deleted mid-walk, or a dangling link
                continue
    return found


def _newest(files: list[StoredFile], limit: int) -> list[RefEntry]:
    _entrys: list[RefEntry] = []
    for newest_file in heapq.nlargest(
        limit,
        files,
        key=lambda limit_item: limit_item.mtime,
    ):
        _entrys.append(_entry(newest_file))
    return _entrys


def listing(
    assets_root: Path,
    owner_id: int,
    kind: FileKind | None,
    limit: int | None,
) -> list[RefEntry]:
    files = stored_files(assets_root, kind)
    if limit is not None:
        return _newest(files, limit)
    stored = {}
    for file_item in files:
        stored[file_item.path] = file_item
    used: list[RefEntry] = []
    web = settings.web
    for ref in ref_usage.recent(owner_id, web.max_ref_limit):
        file = stored.pop(ref.path, None)
        if file is not None:
            used.append(_entry(file, ref.used_at))
        if len(used) == web.recent_used_limit:
            break
    return used + _newest(list(stored.values()), web.recent_upload_limit)


def _restorable(path: str, actor: str | None) -> RestorableRef | None:
    digest = Path(path).name.split("__", 1)[0]
    if (
        actor is None
        or not actor.isdecimal()
        or not assets_constants().digest.fullmatch(digest)
    ):
        return None
    found = downloads.by_asset(int(actor), digest)
    if not found:
        return None
    return RestorableRef(path=path, job_id=found[0].job_id, index=found[0].position)


def missing(
    assets_root: Path,
    paths: list[str],
    actor: str | None = None,
) -> MissingRefs:
    gone = []
    for path_item in paths:
        if not (
            in_asset_root(assets_root, Path(path_item)) and Path(path_item).is_file()
        ):
            gone.append(path_item)
    found = (_restorable(path, actor) for path in gone)
    restorable = []
    for ref in found:
        if ref is not None:
            restorable.append(ref)
    return MissingRefs(
        missing=gone,
        restorable=restorable,
    )


def _stored(assets_root: Path, digest: str) -> StoredRef | None:
    path = next(assets_root.glob(f"{digest}__*"), None)
    if path is None or not path.is_file():
        return None
    return StoredRef(digest=digest, path=str(path))


def stored(assets_root: Path, digests: list[str]) -> StoredRefs:
    found = (_stored(assets_root, digest) for digest in digests)
    stored_2 = []
    for ref in found:
        if ref is not None:
            stored_2.append(ref)
    return StoredRefs(stored=stored_2)


def visible(assets_root: Path, path: str) -> Path:
    file_path = Path(path)
    if not in_asset_root(assets_root, file_path):
        msg = "Invalid path"
        raise ForbiddenError(msg)
    if not file_path.is_file():
        msg = "File not found"
        raise NotFoundError(msg)
    return file_path


def _make_thumb(source: Path, thumb: Path, kind: FileKind, size: int) -> None:
    if thumb.is_file():
        return
    thumb.parent.mkdir(parents=True, exist_ok=True)
    try:
        if kind == FileKind.IMAGE:
            write_atomic(thumb, ImageThumbWriter(source, size))
        else:
            write_video_thumb(source, thumb, size)
    except PREVIEW_ERRORS:
        logger.warning("could not thumbnail %s", source, exc_info=True)
        msg = "Could not generate thumbnail"
        raise NotFoundError(msg) from None


def thumb(assets_root: Path, path: str, size: int) -> Path:
    file_path = visible(assets_root, path)
    kind = FileKind.from_ext(file_path.name)
    if kind not in (FileKind.IMAGE, FileKind.VIDEO):
        msg = "No thumbnail for this file type"
        raise NotFoundError(msg)
    digest = file_path.name.split("__", 1)[0]
    thumb_path = thumbs_dir() / f"{digest}__{size}.webp"
    if not thumb_path.is_file():
        with _making(thumb_path):
            _make_thumb(file_path, thumb_path, kind, size)
    return thumb_path


@lru_cache(maxsize=1024)
def _making(thumb: Path) -> threading.Lock:
    logger.debug("first request for %s makes it, the rest wait", thumb.name)
    return threading.Lock()
