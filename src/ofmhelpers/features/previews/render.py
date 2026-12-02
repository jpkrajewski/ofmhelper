# Copyright (C) 2026 jpkrajewski

import hashlib
import logging
import subprocess
import tempfile
import time
from abc import ABC, abstractmethod
from pathlib import Path
from typing import override

from PIL import Image
from pydantic import BaseModel, ConfigDict

from ofmhelpers.config import settings
from ofmhelpers.features.kinds import FileKind
from ofmhelpers.features.previews.constants import previews_constants
from ofmhelpers.features.previews.errors import FailedBeforeError
from ofmhelpers.media import ffmpeg

logger = logging.getLogger(__name__)


def previews_dir() -> Path:
    return Path(settings.infra.uploads_root) / ".previews"


PREVIEW_ERRORS = (OSError, ValueError, RuntimeError, subprocess.SubprocessError)


class FileWriter(ABC):
    @abstractmethod
    def write(self, dest: Path) -> None: ...


class ImageThumbWriter(FileWriter):
    def __init__(self, source: Path, size: int) -> None:
        self._source = source
        self._size = size

    @override
    def write(self, dest: Path) -> None:
        write_image_thumb(self._source, dest, self._size)


class FfmpegWriter(FileWriter):
    def __init__(self, arguments: list[str], timeout_s: int) -> None:
        self._arguments = arguments
        self._timeout_s = timeout_s

    @override
    def write(self, dest: Path) -> None:
        ffmpeg.run_bytes([*self._arguments, str(dest)], self._timeout_s)


class BytesWriter(FileWriter):
    def __init__(self, content: bytes) -> None:
        self._content = content

    @override
    def write(self, dest: Path) -> None:
        dest.write_bytes(self._content)


def write_atomic(dest: Path, writer: FileWriter) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        dir=dest.parent,
        suffix=dest.suffix,
        delete=False,
    ) as tmp:
        tmp_path = Path(tmp.name)
    try:
        writer.write(tmp_path)
        tmp_path.replace(dest)
    finally:
        tmp_path.unlink(missing_ok=True)
    return dest


def write_image_thumb(source: Path, dest: Path, size: int) -> None:
    with Image.open(source) as img:
        img.thumbnail((size, size))
        img.convert("RGB").save(dest, "WEBP")


def write_video_thumb(
    source: Path,
    dest: Path,
    size: int,
    *,
    pre_filter: str = "",
    at_s: float = 0,
) -> None:
    arguments = [
        ffmpeg.binary("ffmpeg"),
        "-y",
        "-loglevel",
        "error",
        "-ss",
        f"{at_s:.3f}",
        "-i",
        str(source),
        "-frames:v",
        "1",
        "-vf",
        f"{pre_filter}scale={size}:{size}:force_original_aspect_ratio=decrease",
        "-f",
        "webp",
    ]
    write_atomic(dest, FfmpegWriter(arguments, settings.web.ffmpeg_timeout_s))


def write_video_preview(
    source: Path,
    dest: Path,
    *,
    pre_filter: str = "",
    height: int | None = None,
    maxrate: str | None = None,
) -> None:
    cfg = settings.web
    height = height or cfg.preview_height
    maxrate = maxrate or cfg.preview_maxrate
    arguments = [
        ffmpeg.binary("ffmpeg"),
        "-y",
        "-loglevel",
        "error",
        "-i",
        str(source),
        "-vf",
        f"{pre_filter}scale=-2:'min({height},ih)'",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "26",
        "-maxrate",
        maxrate,
        "-bufsize",
        maxrate,
        "-pix_fmt",
        "yuv420p",
        "-threads",
        "2",
        "-c:a",
        "aac",
        "-b:a",
        "96k",
        "-movflags",
        "+faststart",
        "-f",
        "mp4",
    ]
    write_atomic(dest, FfmpegWriter(arguments, cfg.preview_timeout_s))


def preview_path(job_id: str, index: int, kind: FileKind) -> Path:
    suffix = ".mp4" if kind == FileKind.VIDEO else ".webp"
    return previews_dir() / f"{job_id}_{index}{suffix}"


def poster_path(job_id: str, index: int) -> Path:
    return previews_dir() / f"{job_id}_{index}_{settings.web.poster_size}.webp"


def failed_path(job_id: str, index: int) -> Path:
    return previews_dir() / f"{job_id}_{index}.failed"


def drop_previews(job_id: str, index: int, kind: FileKind) -> None:
    for stale in (
        preview_path(job_id, index, kind),
        poster_path(job_id, index),
        failed_path(job_id, index),
    ):
        stale.unlink(missing_ok=True)


def _stamp(source: Path) -> str:
    stat = source.stat()
    return f"{stat.st_size}:{stat.st_mtime_ns}"


class ResultPreview:
    def __init__(self, *, source: Path, job_id: str, index: int) -> None:
        self.source = source
        self.job_id = job_id
        self.index = index

    def _failures(self) -> int:
        marker = failed_path(self.job_id, self.index)
        try:
            if (
                marker.stat().st_mtime
                <= time.time() - previews_constants().retry_failed_s
            ):
                return 0
            stamp, _, count = marker.read_text(encoding="utf-8").rpartition(":")
            return int(count) if stamp == _stamp(self.source) else 0
        except FileNotFoundError:
            logger.debug("preview %s never failed", marker.name, exc_info=True)
            return 0
        except OSError, ValueError:
            logger.warning("preview marker %s unreadable", marker.name, exc_info=True)
            return 0

    def failed_before(self) -> bool:
        return self._failures() >= previews_constants().fails_to_block

    def mark_failed(self) -> None:
        try:
            count = self._failures() + 1
            marker = failed_path(self.job_id, self.index)
            marker.parent.mkdir(parents=True, exist_ok=True)
            marker.write_text(f"{_stamp(self.source)}:{count}", encoding="utf-8")
        except OSError:
            logger.warning(
                "preview failure of %s not marked",
                self.source,
                exc_info=True,
            )

    def make(self) -> Path:
        source = self.source
        kind = FileKind.from_ext(source.name)
        dest = preview_path(self.job_id, self.index, kind)
        if dest.is_file():
            return dest
        if self.failed_before():
            msg = f"preview of {source.name} failed lately"
            raise FailedBeforeError(msg)
        try:
            if kind == FileKind.VIDEO:
                write_video_preview(source, dest)
            else:
                size = settings.web.image_preview_px
                write_atomic(dest, ImageThumbWriter(source, size))
        except PREVIEW_ERRORS:
            self.mark_failed()
            raise
        return dest

    def poster(self) -> Path:
        dest = poster_path(self.job_id, self.index)
        if not dest.is_file():
            write_video_thumb(self.source, dest, settings.web.poster_size)
        return dest


def file_thumb(source: Path) -> Path:
    stat = source.stat()
    key = f"{source}:{stat.st_size}:{stat.st_mtime_ns}".encode()
    dest = previews_dir() / "files" / f"{hashlib.sha256(key).hexdigest()[:32]}.webp"
    if dest.is_file():
        return dest
    size = settings.web.poster_size
    if FileKind.from_ext(source.name) == FileKind.VIDEO:
        write_video_thumb(source, dest, size)
    else:
        write_atomic(dest, ImageThumbWriter(source, size))
    return dest


class _Source(BaseModel):
    model_config = ConfigDict(frozen=True)
    index: int
    path: Path
    kind: FileKind


def _media(sources: list[str | None]) -> list[_Source]:
    found: list[_Source] = []
    for index, raw in enumerate(sources):
        if raw is None:
            continue
        path = Path(raw)
        kind = FileKind.from_ext(path.name)
        if kind in (FileKind.IMAGE, FileKind.VIDEO) and path.is_file():
            found.append(_Source(index=index, path=path, kind=kind))
    return found


def is_warm(job_id: str, sources: list[str | None]) -> bool:
    return all(
        ResultPreview(source=item.path, job_id=job_id, index=item.index).failed_before()
        or (
            preview_path(job_id, item.index, item.kind).is_file()
            and (
                item.kind != FileKind.VIDEO or poster_path(job_id, item.index).is_file()
            )
        )
        for item in _media(sources)
    )


def warm_previews(job_id: str, sources: list[str | None]) -> None:
    for item in _media(sources):
        path = item.path
        result = ResultPreview(source=path, job_id=job_id, index=item.index)
        if result.failed_before():
            continue
        try:
            result.make()
        except PREVIEW_ERRORS:
            logger.warning("could not preview %s", path, exc_info=True)
        if item.kind != FileKind.VIDEO:
            continue
        try:
            result.poster()
        except PREVIEW_ERRORS:
            result.mark_failed()
            logger.warning("could not make a poster of %s", path, exc_info=True)
