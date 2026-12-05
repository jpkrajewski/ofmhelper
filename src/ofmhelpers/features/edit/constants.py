# Copyright (C) 2026 jpkrajewski

import re
from functools import lru_cache

from pydantic import BaseModel, ConfigDict


class EditConstants(BaseModel):
    model_config = ConfigDict(frozen=True)

    speeds: tuple[float, ...] = (0.5, 0.75, 1.0, 1.25, 1.5, 2.0)
    turns: tuple[int, ...] = (0, 90, 180, 270)
    gone: str = "That video is gone: pick it again"
    unreadable: str = "Could not read this video: pick another one"
    not_prepared: str = "Could not make the light copy: open the video again"
    no_frame: str = "Could not save this frame: try again"
    busy: str = "Busy saving frames: try again"
    replaced: str = "Another video was opened"
    join_fps: float = 30.0
    join_max_fps: float = 60.0
    sha256: re.Pattern[str] = re.compile(r"[0-9a-f]{64}")


@lru_cache(maxsize=1)
def edit_constants() -> EditConstants:
    return EditConstants()
