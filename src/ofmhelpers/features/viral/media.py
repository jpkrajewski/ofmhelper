# Copyright (C) 2026 jpkrajewski

lazy from pathlib import Path

from ofmhelpers.features.viral.constants import viral_constants
from ofmhelpers.media.ffmpeg import binary, run


def has_audio(path: Path) -> bool:
    out = run(
        [
            binary("ffprobe"),
            "-v",
            "error",
            "-select_streams",
            "a",
            "-show_entries",
            "stream=index",
            "-of",
            "csv=p=0",
            str(path),
        ],
        timeout_s=viral_constants().timeout_s,
    )
    return bool(out.strip())


def add_audio(video: Path, audio: Path) -> None:
    out = video.with_name(f"{video.stem}.muxed.mp4")
    run(
        [
            binary("ffmpeg"),
            "-y",
            "-loglevel",
            "error",
            "-i",
            str(video),
            "-i",
            str(audio),
            "-map",
            "0:v:0",
            "-map",
            "1:a:0",
            "-c",
            "copy",
            "-shortest",
            "-movflags",
            "+faststart",
            str(out),
        ],
        timeout_s=viral_constants().timeout_s,
    )
    out.replace(video)
