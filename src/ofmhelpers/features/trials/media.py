# Copyright (C) 2026 jpkrajewski

import logging
from functools import lru_cache
lazy from pathlib import Path

from ofmhelpers.config import settings
from ofmhelpers.features.previews.render import (
    PREVIEW_ERRORS,
    FfmpegWriter,
    write_atomic,
    write_video_preview,
    write_video_thumb,
)
from ofmhelpers.features.trials.constants import trials_constants
from ofmhelpers.media import ffmpeg
from ofmhelpers.media.recorder import load_profile
from ofmhelpers.media.repurpose.devices import load_device
from ofmhelpers.media.video_probe import duration_s

logger = logging.getLogger(__name__)


@lru_cache(maxsize=1)
def _to_sdr() -> str:
    recorder = load_device(trials_constants().sdr_device).recorder
    if recorder is None:
        return ""
    video = load_profile(recorder.profile).video
    return (
        f"zscale=tin={video.color_transfer}:pin={video.color_primaries}"
        f":min={video.color_space}"
        f":t=bt709:p=bt709:m=bt709:npl={video.sdr_white_nits},format=yuv420p,"
    )


def _fresh(dest: Path, copy: Path) -> bool:
    return dest.is_file() and dest.stat().st_mtime_ns >= copy.stat().st_mtime_ns


def preview(copy: Path) -> Path:
    dest = preview_path(copy)
    if not _fresh(dest, copy):
        write_video_preview(
            copy,
            dest,
            pre_filter=_to_sdr(),
            height=trials_constants().preview_height,
            maxrate=trials_constants().preview_maxrate,
        )
    return dest


def preview_path(copy: Path) -> Path:
    return copy.with_suffix(f".preview{trials_constants().preview_height}.mp4")


def poster_path(copy: Path) -> Path:
    return copy.with_suffix(".poster.webp")


def poster(copy: Path, *, again: bool = False) -> Path:
    dest = poster_path(copy)
    if again or not _fresh(dest, copy):
        middle = duration_s(copy, settings.web.ffmpeg_timeout_s) / 2
        write_video_thumb(
            copy,
            dest,
            settings.web.poster_size,
            pre_filter=_to_sdr(),
            at_s=middle,
        )
    return dest


def ai_proxy(src: Path) -> Path:
    dest = src.with_suffix(".ai.mp4")
    if _fresh(dest, src):
        return dest

    arguments = [
        ffmpeg.binary("ffmpeg"),
        "-y",
        "-loglevel",
        "error",
        "-i",
        str(src),
        "-vf",
        f"scale=-2:'min({trials_constants().ai_height},ih)',fps={trials_constants().ai_fps},format=yuv420p",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "30",
        "-c:a",
        "aac",
        "-ac",
        "1",
        "-b:a",
        "64k",
        "-movflags",
        "+faststart",
        "-f",
        "mp4",
    ]
    writer = FfmpegWriter(arguments, settings.web.preview_timeout_s)
    try:
        return write_atomic(dest, writer)
    except PREVIEW_ERRORS:
        logger.warning("trials: AI proxy of %s failed", src, exc_info=True)
        return src
