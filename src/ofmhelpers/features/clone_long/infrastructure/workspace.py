# Copyright (C) 2026 jpkrajewski

import logging
import subprocess
import time
from pathlib import Path

from ofmhelpers.config import settings
from ofmhelpers.features.clone_long.constants import clone_long_constants
from ofmhelpers.features.clone_long.domain.enums import JobState
from ofmhelpers.features.clone_long.errors import (
    AssemblyError,
    AssemblyTimeoutError,
)
from ofmhelpers.features.removal import TreeRemoval
lazy from ofmhelpers.features.clone_long.domain.models import PiecePlan, Shape
lazy from ofmhelpers.features.clone_long.infrastructure.ffmpeg import VideoTools
lazy from ofmhelpers.features.clone_long.infrastructure.repository import (
    WorkflowRepository,
)

logger = logging.getLogger(__name__)


def work_root() -> Path:
    return Path(settings.infra.uploads_root) / clone_long_constants().work_folder


class Workspace:
    def __init__(self, job_id: str, tools: VideoTools) -> None:
        self.job_id = job_id
        self.tools = tools
        self.folder = work_root() / job_id

    def cut(self, index: int) -> Path:
        return self.folder / f"piece_{index}.mp4"

    def result(self, index: int) -> Path:
        return self.folder / f"result_{index}.mp4"

    def chain(self, index: int) -> Path:
        return self.folder / f"chain_{index}.png"

    def output(self) -> Path:
        name = clone_long_constants().output_name.format(job_id=self.job_id)
        return Path(settings.aigen.out_dir) / name

    def exists(self) -> bool:
        return self.folder.is_dir()

    def make_cut(self, source: Path, piece: PiecePlan, size: Shape | None) -> Path:
        cut = self.cut(piece.index)
        if not cut.is_file():
            self.folder.mkdir(parents=True, exist_ok=True)
            self.tools.cut(source, piece, cut, size)
        return cut

    def last_frame(self, source: Path, index: int) -> Path:
        frame = self.chain(index)
        if not frame.is_file():
            self.tools.last_frame(source, frame)
        return frame

    def playable(self, path: str | None) -> bool:
        if path is None or not Path(path).is_file():
            return False
        try:
            seconds = self.tools.length(Path(path))
            self.tools.shape(Path(path))
        except OSError as exc:
            msg = f"clone-long {self.job_id}: {path} could not be checked: {exc}"
            raise AssemblyError(msg) from exc
        except RuntimeError as exc:
            if isinstance(exc.__cause__, subprocess.TimeoutExpired):
                raise AssemblyTimeoutError(str(exc)) from exc
            logger.warning(
                "clone-long %s: %s does not play",
                self.job_id,
                path,
                exc_info=True,
            )
            return False
        except ValueError:
            logger.warning(
                "clone-long %s: %s has no length",
                self.job_id,
                path,
                exc_info=True,
            )
            return False
        except KeyError:
            logger.warning(
                "clone-long %s: %s has no picture",
                self.job_id,
                path,
                exc_info=True,
            )
            return False
        return seconds > 0


def prune_stale(keep: str, repository: WorkflowRepository) -> None:
    root = work_root()
    if not root.is_dir():
        return
    oldest = time.time() - settings.clone_long.keep_s
    stale: list[Path] = []
    names: list[str] = []
    for folder in root.iterdir():
        if folder.name != keep and folder.is_dir() and folder.stat().st_mtime < oldest:
            stale.append(folder)
            names.append(folder.name)
    if not stale:
        return
    unfinished: set[str] = set()
    for job in repository.for_jobs(names):
        if job.state not in (JobState.SUCCEEDED, JobState.CANCELLED):
            unfinished.add(job.id)
    for folder in stale:
        if folder.name in unfinished:
            continue
        removal = TreeRemoval(folder).run()
        if removal.failures:
            logger.warning(
                "clone-long: %s not fully removed, %d left: %s",
                folder.name,
                len(removal.failures),
                removal.failures,
            )
            continue
        logger.info("clone-long: dropped the stale work folder %s", folder.name)
