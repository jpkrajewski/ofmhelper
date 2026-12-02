# Copyright (C) 2026 jpkrajewski

from functools import lru_cache

from pydantic import BaseModel, ConfigDict


class SnapchatConstants(BaseModel):
    model_config = ConfigDict(frozen=True)

    bar_h: float = 0.0500
    bar_center: float = 0.70
    bar_alpha: float = 0.61
    text_bbox_h: float = 0.0229
    font_bbox_ratio: float = 0.94
    font_env: str = "OFM_SNAPCHAT_FONT"
    font_candidates: tuple[str, ...] = (
        r"C:\Windows\Fonts\arial.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
        "/usr/share/fonts/truetype/liberation2/LiberationSans-Regular.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    )


@lru_cache(maxsize=1)
def snapchat_constants() -> SnapchatConstants:
    return SnapchatConstants()
