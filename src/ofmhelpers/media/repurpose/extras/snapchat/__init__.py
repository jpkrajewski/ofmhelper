# Copyright (C) 2026 jpkrajewski

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from ofmhelpers.config import settings
from ofmhelpers.media.repurpose.extras.snapchat.constants import snapchat_constants


def find_font() -> str:
    chosen = settings.repurpose.snapchat_font
    if chosen and Path(chosen).is_file():
        return chosen
    for candidate in snapchat_constants().font_candidates:
        if Path(candidate).is_file():
            return candidate
    msg = (
        f"no caption font found; set {snapchat_constants().font_env} "
        f"(looked at: {', '.join(snapchat_constants().font_candidates)})"
    )
    raise FileNotFoundError(msg)


def render(text: str, size: tuple[int, int], path: Path) -> Path:
    w, h = size
    bar_h = round(snapchat_constants().bar_h * h)
    bar_y0 = round(snapchat_constants().bar_center * h - bar_h / 2)
    layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    draw.rectangle(
        [0, bar_y0, w, bar_y0 + bar_h],
        fill=(0, 0, 0, round(snapchat_constants().bar_alpha * 255)),
    )
    font = ImageFont.truetype(
        find_font(),
        round(
            snapchat_constants().text_bbox_h * h / snapchat_constants().font_bbox_ratio,
        ),
    )
    bbox = draw.textbbox((0, 0), text, font=font)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    draw.text(
        ((w - tw) / 2 - bbox[0], bar_y0 + (bar_h - th) / 2 - bbox[1]),
        text,
        font=font,
        fill="white",
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    layer.save(path)
    return path
