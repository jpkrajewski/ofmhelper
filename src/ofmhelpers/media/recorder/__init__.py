# Copyright (C) 2026 jpkrajewski

from functools import lru_cache
from pathlib import Path

from ofmhelpers.media.recorder.models import DeviceProfile

__all__ = ["DeviceProfile", "available", "load_profile"]


def available() -> list[str]:
    root = Path(__file__).parent
    return sorted(
        p.name for p in root.iterdir() if p.is_dir() and (p / "profile.json").is_file()
    )


@lru_cache
def load_profile(name: str) -> DeviceProfile:
    if name not in available():
        msg = f"no iPhone profile named {name!r}"
        raise ValueError(msg)
    raw = (Path(__file__).parent / name / "profile.json").read_text(encoding="utf-8")
    return DeviceProfile.model_validate_json(raw)
