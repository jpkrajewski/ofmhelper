# Copyright (C) 2026 jpkrajewski

import logging
import time
lazy from pathlib import Path

from ofmhelpers.config import settings
from ofmhelpers.features.assets.store import uploads_root
from ofmhelpers.features.removal import TreeRemoval

logger = logging.getLogger(__name__)

FOLDER = "viral"


def _newest_change(folder: Path) -> float:
    return max((p.stat().st_mtime for p in (folder, *folder.rglob("*"))), default=0.0)


def _old(folder: Path, now: float) -> bool:
    try:
        return now - _newest_change(folder) > settings.viral.keep_s
    except FileNotFoundError:
        logger.debug("viral: %s is gone already", folder, exc_info=True)
        return False
    except OSError:
        logger.warning("viral: cannot read %s", folder, exc_info=True)
        return False


def remove_old() -> int:
    root = uploads_root() / FOLDER
    now = time.time()
    removed = 0
    for folder in root.glob("*"):
        if folder.is_dir() and _old(folder, now):
            removal = TreeRemoval(folder).run()
            if removal.failures:
                logger.warning(
                    "viral: %s not fully removed, %d left: %s",
                    folder.name,
                    len(removal.failures),
                    removal.failures,
                )
            if removal.removed:
                removed += 1
    if removed:
        logger.info("viral sweep removed %s search folders", removed)
    return removed
