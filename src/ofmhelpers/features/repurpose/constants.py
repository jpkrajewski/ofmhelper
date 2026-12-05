# Copyright (C) 2026 jpkrajewski

from enum import StrEnum
from functools import lru_cache

from pydantic import BaseModel, ConfigDict

DEFAULT_COPIES = 4


class SpoofRefusal(StrEnum):
    NOT_YOUR_MODEL = "Pick one of your models"


class MirrorChoice(StrEnum):
    RANDOM = "random"
    MIRRORED = "mirrored"
    NOT_MIRRORED = "not_mirrored"

    @property
    def mirror_chance(self) -> float | None:
        if self is MirrorChoice.MIRRORED:
            return 1.0
        if self is MirrorChoice.NOT_MIRRORED:
            return 0.0
        return None


class RepurposeConstants(BaseModel):
    model_config = ConfigDict(frozen=True)

    device_label: str = "iPhone 16 Pro Max"
    pipeline: str = "spoof"
    no_video: str = "Pick one video"


@lru_cache(maxsize=1)
def repurpose_constants() -> RepurposeConstants:
    return RepurposeConstants()
