# Copyright (C) 2026 jpkrajewski

from functools import lru_cache
from pathlib import Path

import numpy as np
from pydantic import BaseModel, ConfigDict
lazy from PIL import Image

from ofmhelpers.media.repurpose.checker import audio, frames, sscd, tmk, visual
from ofmhelpers.media.repurpose.checker.constants import checker_constants
from ofmhelpers.media.repurpose.checker.normalize import is_flat, normalize
from ofmhelpers.media.repurpose.checker.schema import (
    AudioScore,
    CheckReport,
    HashKind,
    HashScore,
)
from ofmhelpers.media.repurpose.probe import probe


class _SourceHashes(BaseModel):
    model_config = ConfigDict(frozen=True, arbitrary_types_allowed=True)

    kept: dict[HashKind, np.ndarray]
    times: np.ndarray
    count: int


def _usable(sampled: frames.Sampled) -> visual.TimedFrames:
    images = sampled.images
    items = []
    for each_i, f in enumerate(images):
        if not is_flat(f):
            items.append(each_i)
    picked = items or list(
        range(len(images)),
    )
    items_2 = []
    for picked_item in picked:
        items_2.append(sampled.times[picked_item])
    times = np.array(items_2)
    normalized: list[Image.Image] = []
    for index in picked:
        normalized.append(normalize(images[index]))
    return visual.TimedFrames(images=normalized, times=times)


@lru_cache(maxsize=32)
def _source(path: str, mtime: float, fps: float, timeout_s: int) -> _SourceHashes:
    del mtime
    sampled = frames.sample(Path(path), fps, timeout_s)
    usable = _usable(sampled)
    kept_2 = {}
    for kind in HashKind:
        kept_2[kind] = visual.stored(kind, usable.images)
    return _SourceHashes(
        kept=kept_2,
        times=usable.times,
        count=len(sampled.images),
    )


def check(
    source: str | Path,
    copy: str | Path,
    *,
    fps: float = checker_constants().default_fps,
    source_fps: float = checker_constants().source_fps,
    timeout_s: int = checker_constants().default_timeout_s,
) -> CheckReport:
    source, copy = Path(source), Path(copy)
    stored = _source(str(source), source.stat().st_mtime, source_fps, timeout_s)
    copy_sampled = frames.sample(copy, fps, timeout_s)
    copy_usable = _usable(copy_sampled)
    copy_frames = copy_usable.images
    hashes: list[HashScore] = []
    for kind in HashKind:
        hashes.append(
            visual.score(kind, stored.kept[kind], stored.times, copy_usable, 1 / fps),
        )
    found = (
        [sscd.score(source, source_fps, copy_sampled, 1 / fps, timeout_s)]
        if sscd.available()
        else []
    )
    whole = tmk.compare(source, copy, timeout_s) if tmk.available() else None
    sound = _sound(source, copy, timeout_s)
    return CheckReport(
        source_file=source,
        copy_file=copy,
        source_frames=stored.count,
        copy_frames=len(copy_sampled.images),
        flat_copy_frames=len(copy_sampled.images) - len(copy_frames),
        hashes=hashes,
        descriptors=found,
        tmk=whole,
        audio=sound,
        looks_like_source=any(
            h.sequence.share >= checker_constants().caught_share for h in hashes
        )
        or any(d.sequence.share >= checker_constants().caught_share for d in found)
        or bool(whole and whole.matched),
        sounds_like_source=_sounds_like_source(sound),
    )


def _sound(source: Path, copy: Path, timeout_s: int) -> AudioScore | None:
    if not probe(source, timeout_s).has_audio:
        return None
    if not probe(copy, timeout_s).has_audio:
        return None
    return audio.compare(
        _source_sound(str(source), source.stat().st_mtime, timeout_s),
        audio.fingerprint(copy, timeout_s),
    )


@lru_cache(maxsize=32)
def _source_sound(path: str, mtime: float, timeout_s: int) -> list[int]:
    del mtime
    return audio.fingerprint(Path(path), timeout_s)


def _sounds_like_source(sound: AudioScore | None) -> bool | None:
    return sound.matched_share >= checker_constants().caught_share if sound else None


def check_sound_again(
    picture: CheckReport,
    *,
    timeout_s: int = checker_constants().default_timeout_s,
) -> CheckReport:
    sound = _sound(picture.source_file, picture.copy_file, timeout_s)
    return CheckReport(
        source_file=picture.source_file,
        copy_file=picture.copy_file,
        source_frames=picture.source_frames,
        copy_frames=picture.copy_frames,
        flat_copy_frames=picture.flat_copy_frames,
        hashes=picture.hashes,
        descriptors=picture.descriptors,
        tmk=picture.tmk,
        audio=sound,
        looks_like_source=picture.looks_like_source,
        sounds_like_source=_sounds_like_source(sound),
    )
