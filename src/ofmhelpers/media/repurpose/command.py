# Copyright (C) 2026 jpkrajewski

import datetime as dt
from fractions import Fraction
from pathlib import Path
lazy import random

from pydantic import BaseModel, ConfigDict

from ofmhelpers.media.ffmpeg import binary
from ofmhelpers.media.repurpose.constants import repurpose_constants
from ofmhelpers.media.repurpose.devices import CreationTime, Device
from ofmhelpers.media.repurpose.probe import Source
from ofmhelpers.media.repurpose.transformations.audio import (
    AudioTransformer,
    room_tone_input,
)
from ofmhelpers.media.repurpose.transformations.video import (
    Timeline,
    VideoTransformer,
)
from ofmhelpers.media.repurpose.values import draw, draw_int, pick


class EncodeDraws(BaseModel):
    model_config = ConfigDict(frozen=True)
    x264_preset: str
    crf: int | None
    bitrate_kbps: int | None
    gop: int | None
    bframes: int | None
    fps: str | None
    audio_kbps: int
    creation_time: dt.datetime

    def working_fps(self, source: Source, speed: float) -> float | None:
        if self.fps is None or source.fps is None:
            return None
        working = float(Fraction(self.fps)) / speed
        return working if source.fps > working else None


def draw_encode(
    device: Device,
    source: Source,
    rng: random.Random,
    recorded_at: dt.datetime | None = None,
) -> EncodeDraws:
    v, tags = device.video, device.tags
    if recorded_at is not None:
        now = recorded_at.astimezone(dt.UTC)
    else:
        now = dt.datetime.now(dt.UTC)
        if tags.creation_time == CreationTime.RECENT:
            now -= dt.timedelta(days=rng.random() * tags.recent_days)
    bitrate = draw_int(v.bitrate_kbps, rng)
    return EncodeDraws(
        x264_preset=pick(v.preset, rng) or "fast",
        crf=None if bitrate else draw_int(v.crf, rng),
        bitrate_kbps=bitrate,
        gop=draw_int(v.gop, rng),
        bframes=draw_int(v.bframes, rng),
        fps=v.frame_rate(source, rng),
        audio_kbps=round(draw(device.audio.bitrate_kbps, rng) or 192),
        creation_time=now.replace(microsecond=0),
    )


def input_args(src: Path, timeline: Timeline) -> list[str]:
    args = ["-ss", f"{timeline.start_s:.3f}"] if timeline.start_s > 0 else []
    return [*args, "-t", f"{timeline.duration_s:.3f}", "-i", str(src)]


class EncodeJob(BaseModel):
    model_config = ConfigDict(frozen=True, arbitrary_types_allowed=True)
    src: Path
    dst: Path
    source: Source
    video: VideoTransformer
    audio: AudioTransformer
    device: Device
    encode: EncodeDraws
    makeup_db: float


def build(job: EncodeJob, work_dir: Path) -> list[str]:
    source, video, audio = job.source, job.video, job.audio
    device, encode = job.device, job.encode
    room_tone = audio.settings.room_tone and not source.has_audio
    caption_png = video.write_caption(work_dir)
    args = [binary("ffmpeg"), "-y", "-loglevel", "error"]
    args += input_args(job.src, video.timeline)
    if room_tone:
        seconds = (
            video.timeline.duration_s / video.timeline.speed
            + repurpose_constants().room_tone_slack_s
        )
        args += room_tone_input(seconds, device.audio.sample_rate)
    caption_input = None
    if caption_png:
        caption_input = 2 if room_tone else 1
        args += ["-i", str(caption_png)]
    if encode.fps:
        args += ["-r", encode.fps]
    graph = video.filters(
        work_dir,
        device.video.scaler,
        caption_input,
        encode.working_fps(source, video.timeline.speed),
    )
    args += ["-filter_complex" if caption_input is not None else "-vf", graph]
    if source.has_audio:
        args += ["-filter:a", audio.filters(job.makeup_db)]
        args += audio_encode_args(device, encode)
    elif room_tone:
        args += ["-shortest", *audio_encode_args(device, encode)]
    else:
        args += ["-an"]
    args += _video_encode(device, encode)
    args += container_args(device, encode, has_audio=source.has_audio or room_tone)
    return [*args, str(job.dst)]


def audio_encode_args(device: Device, encode: EncodeDraws) -> list[str]:
    audio = device.audio
    args = [
        "-c:a",
        audio.codec,
        "-b:a",
        f"{encode.audio_kbps}k",
        "-ar",
        str(audio.sample_rate),
        "-ac",
        str(audio.channels),
    ]
    return [*args, "-flags:a", "+bitexact"] if audio.bitexact else args


def _video_encode(device: Device, encode: EncodeDraws) -> list[str]:
    video = device.video
    args = ["-c:v", video.codec, "-profile:v", video.profile]
    if video.level:
        args += ["-level:v", video.level]
    args += ["-preset", encode.x264_preset]
    return [*args, *_rate_args(device, encode), *_stream_args(device)]


def _rate_args(device: Device, encode: EncodeDraws) -> list[str]:
    video = device.video
    args: list[str] = []
    if encode.bitrate_kbps:
        kbps = encode.bitrate_kbps
        args += [
            "-b:v",
            f"{kbps}k",
            "-maxrate:v",
            f"{round(kbps * video.maxrate_factor)}k",
            "-bufsize:v",
            f"{round(kbps * video.bufsize_factor)}k",
        ]
    elif encode.crf is not None:
        args += ["-crf", str(encode.crf)]
    if encode.gop is not None:
        args += ["-g", str(encode.gop)]
    if encode.bframes is not None:
        args += ["-bf", str(encode.bframes)]
    return args


def _stream_args(device: Device) -> list[str]:
    video = device.video
    args: list[str] = []
    if video.x264_params:
        args += ["-x264-params", video.x264_params]
    if video.tag:
        args += ["-tag:v", video.tag]
    if video.strip_sei:
        args += ["-bsf:v", repurpose_constants().sei_strip]
    args += ["-pix_fmt", video.pix_fmt]
    for flag, value in (
        ("-colorspace", video.colorspace),
        ("-color_primaries", video.color_primaries),
        ("-color_trc", video.color_trc),
        ("-color_range", video.color_range),
    ):
        if value:
            args += [flag, value]
    if video.timescale:
        args += ["-video_track_timescale", str(video.timescale)]
    return args


def container_args(
    device: Device,
    encode: EncodeDraws,
    *,
    has_audio: bool,
) -> list[str]:
    c, tags = device.container, device.tags
    args = ["-map_metadata", "-1"]
    if c.bitexact:
        args += ["-fflags", "+bitexact", "-flags:v", "+bitexact"]
    if c.brand:
        args += ["-brand", c.brand]
    when = encode.creation_time.strftime(repurpose_constants().iso)
    scopes = [("-metadata", tags.format), ("-metadata:s:v:0", tags.video)]
    if has_audio:
        scopes.append(("-metadata:s:a:0", tags.audio))
    for flag, values in scopes:
        for key, value in values.items():
            args += [flag, f"{key}={value.replace('{creation_time}', when)}"]
    return [*args, "-movflags", "".join(c.movflags)]
