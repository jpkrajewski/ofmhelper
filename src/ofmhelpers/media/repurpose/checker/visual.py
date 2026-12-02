# Copyright (C) 2026 jpkrajewski

import statistics
lazy from collections.abc import Callable

import imagehash
import numpy as np
import pdqhash
from PIL import Image
from pydantic import BaseModel, ConfigDict

from ofmhelpers.media.repurpose.checker.normalize import dihedral, views
from ofmhelpers.media.repurpose.checker.schema import HashKind, HashScore
from ofmhelpers.media.repurpose.checker.sequence import best_line

SAME_PICTURE: dict[HashKind, int] = {
    HashKind.PDQ: 64,
    HashKind.PHASH: 12,
    HashKind.DHASH: 6,
    HashKind.WHASH: 6,
}

_IMAGEHASH: dict[HashKind, Callable[[Image.Image], imagehash.ImageHash]] = {
    HashKind.PHASH: imagehash.phash,
    HashKind.DHASH: imagehash.dhash,
    HashKind.WHASH: imagehash.whash,
}


def _packed(bits: np.ndarray) -> np.ndarray:
    return np.packbits(np.asarray(bits, dtype=bool).ravel())


def _pdq(image: Image.Image) -> np.ndarray:
    return np.ascontiguousarray(np.asarray(image.convert("RGB")))


def _stored(kind: HashKind, frame: Image.Image) -> np.ndarray:
    if kind is HashKind.PDQ:
        _packeds = []
        for each_v in views(frame):
            _packeds.append(_packed(pdqhash.compute(_pdq(each_v))[0]))
        return np.stack(_packeds)
    hasher = _IMAGEHASH[kind]
    _packeds_2 = []
    for each_v_2 in views(frame):
        _packeds_2.append(_packed(hasher(each_v_2).hash))
    return np.stack(_packeds_2)


def _queried(kind: HashKind, frame: Image.Image) -> np.ndarray:
    if kind is HashKind.PDQ:
        _packeds = []
        for each_v in views(frame):
            for dihedral_hash in pdqhash.compute_dihedral(_pdq(each_v))[0]:
                _packeds.append(_packed(dihedral_hash))
        return np.stack(
            _packeds,
        )
    hasher = _IMAGEHASH[kind]
    _packeds_2 = []
    for each_v_2 in views(frame):
        for rotated in dihedral(each_v_2):
            _packeds_2.append(_packed(hasher(rotated).hash))
    return np.stack(
        _packeds_2,
    )


def stored(kind: HashKind, source: list[Image.Image]) -> np.ndarray:
    _storeds = []
    for source_item in source:
        _storeds.append(_stored(kind, source_item))
    return np.stack(_storeds)


def distances(kind: HashKind, kept: np.ndarray, copy: list[Image.Image]) -> np.ndarray:
    rows = []
    for frame in copy:
        query = _queried(kind, frame)
        xor = query[:, None, None, :] ^ kept[None, :, :, :]
        rows.append(np.bitwise_count(xor).sum(axis=-1).min(axis=(0, 2)))
    return np.stack(rows)


class TimedFrames(BaseModel):
    model_config = ConfigDict(frozen=True, arbitrary_types_allowed=True)

    images: list[Image.Image]
    times: np.ndarray


def score(
    kind: HashKind,
    kept: np.ndarray,
    source_t: np.ndarray,
    copy: TimedFrames,
    sample_s: float,
) -> HashScore:
    dist = distances(kind, kept, copy.images)
    threshold = SAME_PICTURE[kind]
    nearest = []
    for each_d in dist.min(axis=1):
        nearest.append(int(each_d))
    return HashScore(
        kind=kind,
        bits=256 if kind is HashKind.PDQ else 64,
        threshold=threshold,
        nearest=nearest,
        median=statistics.median(nearest),
        minimum=min(nearest),
        matched_share=round(sum(d <= threshold for d in nearest) / len(nearest), 3),
        sequence=best_line(dist <= threshold, copy.times, source_t, sample_s),
    )
