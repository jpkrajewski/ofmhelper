# Copyright (C) 2026 jpkrajewski

from functools import lru_cache

from pydantic import BaseModel, ConfigDict


class LabConstants(BaseModel):
    model_config = ConfigDict(frozen=True)

    timeout_s: int = 900
    copy_fps: float = 1.0
    source_fps: float = 10.0
    device: str = "strip"
    measure_timeout_s: int = 900
    fps: int = 30
    rate: int = 16000
    frame: int = 512
    hop: int = 256
    bands: int = 48
    max_lag: int = 40
    min_frames: int = 50
    min_loud: int = 25
    methods: tuple[str, ...] = ("pdq", "phash", "dhash", "whash", "sscd", "tmk")
    video_picks: dict[str, float] = {"safe": 1.0, "balanced": 3.0, "wild": 8.0}
    audio_picks: dict[str, float] = {"safe": 1.5, "balanced": 3.0, "wild": 99.0}
    validation_seeds: tuple[int, ...] = (11, 12)
    example_clips: int = 2
    caught_percent: int = 50
    vmaf_drop: float = 3.0
    default_baseline: float = 95.0
    seeds: dict[str, int] = {"video": 16, "audio": 8}
    random_on: float = 0.35
    phase_ends: dict[str, float] = {"ablation": 0.35, "random": 0.60, "search": 1.0}
    over_cap: float = 1.5


@lru_cache(maxsize=1)
def lab_constants() -> LabConstants:
    return LabConstants()
