# Copyright (C) 2026 jpkrajewski

lazy from pathlib import Path

from ofmhelpers.media.ffmpeg import binary, run_log
from ofmhelpers.media.repurpose.command import input_args
from ofmhelpers.media.repurpose.constants import repurpose_constants
lazy from ofmhelpers.media.repurpose.transformations.video import Timeline


def mean_volume_db(
    src: Path,
    timeline: Timeline,
    af: str,
    timeout_s: int,
) -> float:
    log = run_log(
        [
            binary("ffmpeg"),
            "-nostats",
            "-loglevel",
            "info",
            *input_args(src, timeline),
            "-vn",
            "-af",
            f"{af},volumedetect",
            "-f",
            "null",
            "-",
        ],
        timeout_s,
    )
    match = repurpose_constants().mean_volume.search(log)
    if match is None:
        msg = "volumedetect printed no mean volume"
        raise RuntimeError(msg)
    return float(match.group(1))


def makeup_db(src: Path, timeline: Timeline, af: str, timeout_s: int) -> float:
    source = mean_volume_db(src, timeline, "anull", timeout_s)
    processed = mean_volume_db(src, timeline, af, timeout_s)
    return round(
        min(repurpose_constants().makeup_max_db, max(0.0, source - processed)),
        2,
    )
