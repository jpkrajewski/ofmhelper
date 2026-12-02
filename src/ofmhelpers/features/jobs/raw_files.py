# Copyright (C) 2026 jpkrajewski

import logging
import time
from pathlib import Path

from ofmhelpers.config import settings
from ofmhelpers.db.jobs.store import files_naming
from ofmhelpers.features.kinds import FileKind
from ofmhelpers.integrations.ai_providers import tasks
from ofmhelpers.utils.json_strings import strings_in

logger = logging.getLogger(__name__)


def _named(out: Path) -> set[str]:
    unique_names: set[str] = set()
    for value in files_naming(out.name):
        for text in strings_in(value):
            if out.name in text:
                unique_names.add(Path(text).name)
    return unique_names


def _task_ids() -> list[str]:
    join_results: list[str] = []
    for task in tasks.remembered():
        join_results.append(
            "".join(c if c.isalnum() or c in "-_" else "_" for c in task.task_id),
        )
    return join_results


def _media_files(out: Path) -> list[Path]:
    files = []
    try:
        for path in out.iterdir():
            kind = FileKind.from_ext(path.name)
            if kind in (FileKind.IMAGE, FileKind.VIDEO, FileKind.AUDIO):
                files.append(path)
    except FileNotFoundError:
        logger.debug("raw-file sweep: %s not made yet", out, exc_info=True)
        return []
    return files


def stale(now: float) -> list[Path]:
    out = Path(settings.aigen.out_dir)
    keep_s = settings.aigen.raw_keep_s
    files = _media_files(out)
    old = []
    for path in files:
        try:
            stat = path.stat()
        except FileNotFoundError:
            logger.debug("raw file %s gone meanwhile", path.name, exc_info=True)
            continue
        except OSError:
            logger.warning("raw file %s not read", path.name, exc_info=True)
            continue
        if path.info.is_file() and now - stat.st_mtime > keep_s:
            old.append(path)
    if not old:
        return []
    named, task_ids = _named(out), _task_ids()
    paths: list[Path] = []
    for old_item in old:
        if old_item.name not in named and not any(
            task_id in old_item.name for task_id in task_ids
        ):
            paths.append(old_item)
    return paths


def remove_old() -> None:
    removed, freed = 0, 0
    for path in stale(time.time()):
        try:
            size = path.stat().st_size
            path.unlink()
        except OSError:
            logger.warning("raw file %s not removed", path.name, exc_info=True)
            continue
        removed += 1
        freed += size
    if removed:
        logger.info("raw-file sweep removed %d files, %.1f GB", removed, freed / 1e9)
