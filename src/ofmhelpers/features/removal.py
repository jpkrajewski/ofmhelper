# Copyright (C) 2026 jpkrajewski

import logging
lazy from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

logger = logging.getLogger(__name__)


class RemovalFailure(BaseModel):
    model_config = ConfigDict(frozen=True)
    path: str
    reason: str


class FolderRemoval(BaseModel):
    removed: bool
    failures: list[RemovalFailure] = Field(default_factory=list)


class TreeRemoval:
    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.failures: list[RemovalFailure] = []

    def run(self) -> FolderRemoval:
        for parent, folders, files in self.folder.walk(top_down=False):
            for name in files:
                self._remove(parent / name, folder=False)
            for name in folders:
                self._remove(parent / name, folder=True)
        self._remove(self.folder, folder=True)
        return FolderRemoval(removed=not self.folder.exists(), failures=self.failures)

    def _remove(self, path: Path, *, folder: bool) -> None:
        try:
            if folder and not path.is_symlink():
                path.rmdir()
            else:
                path.unlink()
        except FileNotFoundError:
            logger.debug("%s is gone already", path, exc_info=True)
        except OSError as exc:
            logger.warning("%s not removed", path, exc_info=True)
            self.failures.append(
                RemovalFailure(path=str(path), reason=exc.strerror or str(exc)),
            )
