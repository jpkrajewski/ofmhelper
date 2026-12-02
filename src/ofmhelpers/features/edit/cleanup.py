# Copyright (C) 2026 jpkrajewski

import logging
import shutil
import time
from pathlib import Path

from ofmhelpers.config import settings
from ofmhelpers.db.jobs.store import params_naming
from ofmhelpers.features.assets.constants import assets_constants
from ofmhelpers.features.assets.store import assets_root_for_actor
from ofmhelpers.features.edit.service import (
    PREPARE_TASK,
    TASK,
    prepared_dir,
)
from ofmhelpers.features.previews.render import previews_dir
from ofmhelpers.utils.json_strings import strings_in

logger = logging.getLogger(__name__)


def _in_use() -> set[Path]:
    found: set[Path] = set()
    staging = assets_constants().edit_staging
    for named in params_naming(f"/{staging}/", {TASK, PREPARE_TASK}):
        for text in strings_in(named.params):
            if staging in text:
                found.add(Path(text).resolve())
    return found


def _old(path: Path, now: float, age_s: float) -> bool:
    try:
        return now - path.stat().st_mtime > age_s
    except FileNotFoundError:
        logger.debug("edit file %s gone meanwhile", path, exc_info=True)
        return False
    except OSError:
        logger.warning("edit file %s not read", path, exc_info=True)
        return False


def _staging_folders() -> list[Path]:
    root = assets_root_for_actor(actor=None)
    staging = assets_constants().edit_staging
    return [root / staging, *root.glob(f"users/*/{staging}")]


def remove_old() -> None:
    web = settings.web
    now = time.time()
    in_use = _in_use()
    removed = 0
    for folder in _staging_folders():
        for path in folder.glob("*"):
            if (
                path.is_file()
                and _old(path, now, web.edit_keep_s)
                and path.resolve() not in in_use
            ):
                path.unlink(missing_ok=True)
                removed += 1
    for folder in (prepared_dir(), previews_dir() / "strips"):
        for path in folder.glob("*"):
            if path.is_file() and _old(path, now, web.edit_keep_s):
                path.unlink(missing_ok=True)
                removed += 1
    work = Path(settings.infra.uploads_root) / assets_constants().edit_staging
    for path in work.glob("tmp*"):
        if path.is_dir() and _old(path, now, 2 * web.edit_cut_timeout_s):
            shutil.rmtree(path, ignore_errors=True)
            removed += 1
    if removed:
        logger.info("edit sweep removed %s old files", removed)
