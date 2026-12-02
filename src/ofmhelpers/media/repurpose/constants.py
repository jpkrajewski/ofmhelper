# Copyright (C) 2026 jpkrajewski

import re
from functools import lru_cache

from pydantic import BaseModel, ConfigDict


class RepurposeConstants(BaseModel):
    model_config = ConfigDict(frozen=True)

    max_drop_db: float = 10.0
    mean_max_db: float = -6.0
    min_dynamics_db: float = 4.0
    dynamics_loss_db: float = 3.0
    mean: re.Pattern[str] = re.compile(r"mean_volume: (-?[\d.]+)")
    max: re.Pattern[str] = re.compile(r"max_volume: (-?[\d.]+)")
    sei_strip: str = "filter_units=remove_types=6"
    iso: str = "%Y-%m-%dT%H:%M:%S.000000Z"
    room_tone_slack_s: float = 1.0
    compressor_name_offset: int = 42
    compressor_name_len: int = 32
    video_entries: tuple[bytes, ...] = (b"avc1", b"hvc1", b"hev1")
    mean_volume: re.Pattern[str] = re.compile(r"mean_volume: (-?[\d.]+) dB")
    makeup_max_db: float = 30.0
    default_device: str = "strip"
    master_device: str = "master"
    default_timeout_s: int = 600
    fps_tolerance: float = 0.01


@lru_cache(maxsize=1)
def repurpose_constants() -> RepurposeConstants:
    return RepurposeConstants()
