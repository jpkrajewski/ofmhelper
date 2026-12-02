# Copyright (C) 2026 jpkrajewski

import numpy as np
from PIL import Image, ImageFilter, ImageOps
from pydantic import BaseModel, ConfigDict

from ofmhelpers.media.repurpose.checker.constants import checker_constants

_DIHEDRAL = (
    None,
    Image.Transpose.ROTATE_90,
    Image.Transpose.ROTATE_180,
    Image.Transpose.ROTATE_270,
    Image.Transpose.FLIP_LEFT_RIGHT,
    Image.Transpose.FLIP_TOP_BOTTOM,
    Image.Transpose.TRANSPOSE,
    Image.Transpose.TRANSVERSE,
)


def _flat_run(flat: np.ndarray, limit: int) -> int:
    run = 0
    for is_flat in flat[:limit]:
        if not is_flat:
            break
        run += 1
    return run


class Box(BaseModel):
    model_config = ConfigDict(frozen=True)
    left: int
    top: int
    right: int
    bottom: int


def content_box(grey: Image.Image) -> Box:
    pixels = np.asarray(grey, dtype=np.float32)
    height, width = pixels.shape
    rows = pixels.std(axis=1) < checker_constants().flat_std
    cols = pixels.std(axis=0) < checker_constants().flat_std
    top = _flat_run(rows, int(height * checker_constants().max_crop))
    bottom = _flat_run(rows[::-1], int(height * checker_constants().max_crop))
    left = _flat_run(cols, int(width * checker_constants().max_crop))
    right = _flat_run(cols[::-1], int(width * checker_constants().max_crop))
    return Box(left=left, top=top, right=width - right, bottom=height - bottom)


def is_flat(frame: Image.Image) -> bool:
    pixels = np.asarray(ImageOps.grayscale(frame), dtype=np.float32)
    return float(pixels.std()) < checker_constants().flat_frame_std


def normalize(frame: Image.Image) -> Image.Image:
    grey = ImageOps.grayscale(frame)
    box = content_box(grey)
    grey = ImageOps.equalize(grey.crop((box.left, box.top, box.right, box.bottom)))
    grey = grey.filter(ImageFilter.GaussianBlur(checker_constants().blur_radius))
    return grey.resize(
        (checker_constants().size, checker_constants().size),
        Image.Resampling.BILINEAR,
    )


def centre(frame: Image.Image) -> Image.Image:
    margin = round(checker_constants().size * (1 - checker_constants().centre) / 2)
    box = (
        margin,
        margin,
        checker_constants().size - margin,
        checker_constants().size - margin,
    )
    return frame.crop(box).resize(
        (checker_constants().size, checker_constants().size),
        Image.Resampling.BILINEAR,
    )


def views(normalized: Image.Image) -> list[Image.Image]:
    return [normalized, centre(normalized)]


def dihedral(image: Image.Image) -> list[Image.Image]:
    items: list[Image.Image] = []
    for dihedral_item in _DIHEDRAL:
        items.append(image if dihedral_item is None else image.transpose(dihedral_item))
    return items
