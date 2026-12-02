# Copyright (C) 2026 jpkrajewski

import struct
lazy from pathlib import Path

from ofmhelpers.media.ffmpeg import binary, run_bytes
from ofmhelpers.media.repurpose.checker.constants import checker_constants
from ofmhelpers.media.repurpose.checker.schema import AudioScore


def fingerprint(path: Path, timeout_s: int) -> list[int]:
    raw = run_bytes(
        [
            binary("ffmpeg"),
            "-v",
            "error",
            "-i",
            str(path),
            "-vn",
            "-ac",
            "1",
            "-f",
            "chromaprint",
            "-fp_format",
            "raw",
            "-",
        ],
        timeout_s,
    )
    count = len(raw) // 4
    return list(struct.unpack(f"<{count}I", raw[: count * 4]))


def _agreement(a: list[int], b: list[int], offset: int) -> float | None:
    pairs = list(zip(a[max(0, offset) :], b[max(0, -offset) :], strict=False))
    if len(pairs) < checker_constants().min_overlap:
        return None
    differing = sum((x ^ y).bit_count() for x, y in pairs)
    return 1 - differing / (checker_constants().bits * len(pairs))


def _window_matches(source: list[int], window: list[int], at: int) -> bool:
    for start in range(
        at - checker_constants().drift_items,
        at + checker_constants().drift_items + 1,
    ):
        if start < 0 or start + len(window) > len(source):
            continue
        differing = sum(
            (x ^ y).bit_count() for x, y in zip(source[start:], window, strict=False)
        )
        if (
            1 - differing / (checker_constants().bits * len(window))
            >= checker_constants().same_audio
        ):
            return True
    return False


def _matched_share(source: list[int], copy: list[int], offset: int) -> float:
    starts = range(
        0,
        len(copy) - checker_constants().window + 1,
        checker_constants().window,
    )
    if not starts:
        return 0.0
    hits = sum(
        _window_matches(source, copy[s : s + checker_constants().window], s + offset)
        for s in starts
    )
    return round(hits / len(starts), 3)


def compare(source: list[int], copy: list[int]) -> AudioScore:
    best, best_offset = 0.0, 0
    for offset in range(
        -checker_constants().max_offset_items,
        checker_constants().max_offset_items + 1,
    ):
        agreement = _agreement(source, copy, offset)
        if agreement is not None and agreement > best:
            best, best_offset = agreement, offset
    return AudioScore(
        similarity=round(best, 4),
        offset_s=round(best_offset * checker_constants().item_s, 2),
        threshold=checker_constants().same_audio,
        matched_share=_matched_share(source, copy, best_offset),
    )
