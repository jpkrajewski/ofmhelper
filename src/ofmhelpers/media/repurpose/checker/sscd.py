# Copyright (C) 2026 jpkrajewski

from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps
from pydantic import BaseModel, ConfigDict
lazy import torch

from ofmhelpers.config import settings
from ofmhelpers.media.repurpose.checker import frames
from ofmhelpers.media.repurpose.checker.constants import checker_constants
from ofmhelpers.media.repurpose.checker.schema import DescriptorScore
from ofmhelpers.media.repurpose.checker.sequence import best_line

_MEAN = np.array([0.485, 0.456, 0.406], dtype=np.float32)
_STD = np.array([0.229, 0.224, 0.225], dtype=np.float32)


def threshold() -> float:
    return settings.repurpose.sscd_threshold


def available() -> bool:
    path = settings.repurpose.sscd_model
    return path is not None and Path(path).is_file()


@lru_cache(maxsize=1)
def _model(path: str, threads: int) -> torch.jit.ScriptModule:
    torch.set_num_threads(threads)
    return torch.jit.load(path).eval()


class _SourceDescriptors(BaseModel):
    model_config = ConfigDict(frozen=True, arbitrary_types_allowed=True)

    stored: np.ndarray
    times: np.ndarray


def _batch(images: list[Image.Image]) -> np.ndarray:
    width, height = images[0].size
    scale = checker_constants().sscd_size / min(width, height)
    size = (round(width * scale), round(height * scale))
    items = []
    for image in images:
        items.append(
            np.asarray(image.resize(size, Image.Resampling.BICUBIC), dtype=np.float32)
            / 255,
        )
    pixels = np.stack(
        items,
    )
    return ((pixels - _MEAN) / _STD).transpose(0, 3, 1, 2)


def descriptors(images: list[Image.Image]) -> np.ndarray:
    model = _model(
        str(settings.repurpose.sscd_model),
        settings.repurpose.sscd_threads,
    )
    out = []
    with torch.no_grad():
        for start in range(0, len(images), checker_constants().batch):
            batch = torch.from_numpy(
                _batch(images[start : start + checker_constants().batch]),
            )
            out.append(model(batch).numpy())
    found = np.concatenate(out)
    normalized: np.ndarray = found / np.linalg.norm(found, axis=1, keepdims=True)
    return normalized


@lru_cache(maxsize=32)
def _source(path: str, mtime: float, fps: float, timeout_s: int) -> _SourceDescriptors:
    del mtime
    sampled = frames.sample(Path(path), fps, timeout_s)
    return _SourceDescriptors(
        stored=descriptors(sampled.images),
        times=np.array(sampled.times),
    )


def score(
    source: Path,
    source_fps: float,
    copy: frames.Sampled,
    sample_s: float,
    timeout_s: int,
) -> DescriptorScore:
    reference = _source(str(source), source.stat().st_mtime, source_fps, timeout_s)
    plain = descriptors(copy.images)
    mirror_results = []
    for image in copy.images:
        mirror_results.append(ImageOps.mirror(image))
    mirrored = descriptors(mirror_results)
    similarity = np.maximum(plain @ reference.stored.T, mirrored @ reference.stored.T)
    cut = threshold()
    nearest = []
    for each_s in similarity.max(axis=1):
        nearest.append(round(float(each_s), 3))
    return DescriptorScore(
        threshold=cut,
        nearest=nearest,
        median=round(float(np.median(nearest)), 3),
        matched_share=round(sum(s >= cut for s in nearest) / len(nearest), 3),
        sequence=best_line(
            similarity >= cut,
            np.array(copy.times),
            reference.times,
            sample_s,
        ),
    )
