# Copyright (C) 2026 jpkrajewski

import hashlib
import tempfile
import time
from pathlib import Path

from ofmhelpers.config import settings
from ofmhelpers.media.ffmpeg import binary, run
from ofmhelpers.media.repurpose.checker.constants import checker_constants
from ofmhelpers.media.repurpose.checker.schema import TmkScore

THRESHOLD = 0.7
_KEEP_S = 86400


def _tool(name: str) -> Path:
    return Path(settings.repurpose.tmk_dir or "") / name


def available() -> bool:
    return bool(settings.repurpose.tmk_dir) and all(
        _tool(t).is_file() for t in checker_constants().tools
    )


def _hash(video: Path, dst: Path, timeout_s: int) -> Path:
    run(
        [
            str(_tool("tmk-hash-video")),
            "-f",
            binary("ffmpeg"),
            "-i",
            str(video),
            "-o",
            str(dst),
        ],
        timeout_s,
    )
    return dst


def sources_dir() -> Path:
    return Path(settings.infra.uploads_root) / ".tmk"


def _drop_old(folder: Path) -> None:
    oldest = time.time() - _KEEP_S
    for stored in folder.glob("*.tmk"):
        if stored.stat().st_mtime < oldest:
            stored.unlink(missing_ok=True)


def _source(path: str, mtime: float, timeout_s: int) -> Path:
    key = hashlib.sha1(f"{path}|{mtime}".encode(), usedforsecurity=False).hexdigest()
    folder = sources_dir()
    stored = folder / f"{key}.tmk"
    if stored.is_file():
        stored.touch()
        return stored
    folder.mkdir(parents=True, exist_ok=True)
    _drop_old(folder)
    partial = _hash(Path(path), folder / f"{key}.part", timeout_s)
    return partial.replace(stored)


def compare(source: Path, copy: Path, timeout_s: int) -> TmkScore:
    stored = _source(str(source), source.stat().st_mtime, timeout_s)
    with tempfile.TemporaryDirectory(prefix="tmk_") as tmp:
        query = _hash(copy, Path(tmp) / "copy.tmk", timeout_s)
        out = run(
            [
                str(_tool("tmk-two-level-score")),
                "--c1",
                "-1",
                "--c2",
                "-1",
                str(stored),
                str(query),
            ],
            timeout_s,
        ).split()
    match out:
        case [level1, level2, *_]:
            return TmkScore(
                level1=round(float(level1), 4),
                level2=round(float(level2), 4),
                threshold=THRESHOLD,
            )
        case _:
            return TmkScore(level1=0.0, level2=0.0, threshold=THRESHOLD)
