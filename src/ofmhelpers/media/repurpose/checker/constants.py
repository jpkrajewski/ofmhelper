# Copyright (C) 2026 jpkrajewski

import re
from functools import lru_cache

from pydantic import BaseModel, ConfigDict


class CheckerConstants(BaseModel):
    model_config = ConfigDict(frozen=True)

    bits: int = 32
    item_s: float = 4096 / 3 / 11025
    max_offset_items: int = 80
    min_overlap: int = 16
    same_audio: float = 0.7
    window: int = 16
    drift_items: int = 16
    default_fps: float = 1.0
    source_fps: float = 10.0
    default_timeout_s: int = 600
    caught_share: float = 0.5
    max_side: int = 320
    step_share: float = 0.99
    pts: re.Pattern[str] = re.compile(r"pts_time:\s*(-?[0-9.]+)")
    size: int = 256
    centre: float = 0.75
    flat_std: float = 6.0
    max_crop: float = 0.25
    blur_radius: float = 1.5
    flat_frame_std: float = 8.0
    sscd_size: int = 288
    batch: int = 16
    tools: tuple[str, ...] = ("tmk-hash-video", "tmk-two-level-score")


@lru_cache(maxsize=1)
def checker_constants() -> CheckerConstants:
    return CheckerConstants()
