# Copyright (C) 2026 jpkrajewski

from enum import StrEnum
from functools import lru_cache
from pathlib import Path
lazy import random

from pydantic import BaseModel, ConfigDict, Field

from ofmhelpers.config.types import Place
from ofmhelpers.media.repurpose.devices.constants import devices_constants
from ofmhelpers.media.repurpose.values import Value, even
from ofmhelpers.media.size import Size
lazy from ofmhelpers.media.repurpose.probe import Source

_HERE = Path(__file__).parent

_STANDARD_RATES = (
    ("24000/1001", 24000 / 1001),
    ("24", 24.0),
    ("25", 25.0),
    ("30000/1001", 30000 / 1001),
    ("30", 30.0),
    ("50", 50.0),
    ("60000/1001", 60000 / 1001),
    ("60", 60.0),
)
_NTSC_FAMILIES = ((30, ("30000/1001", "30")), (60, ("60000/1001", "60")))


class VideoEncode(BaseModel):
    model_config = ConfigDict(frozen=True)
    codec: str = "libx264"
    profile: str = "high"
    level: str | None = None
    preset: list[str] | str = "fast"
    crf: Value | None = 23
    bitrate_kbps: Value | None = None
    maxrate_factor: float = 1.2
    bufsize_factor: float = 2.0
    gop: Value | None = None
    bframes: Value | None = None
    x264_params: str | None = None
    tag: str | None = None
    strip_sei: bool = False
    pix_fmt: str = "yuv420p"
    colorspace: str | None = None
    color_primaries: str | None = None
    color_trc: str | None = None
    color_range: str | None = None
    timescale: int | None = None
    fps: float | str = 30
    max_width: int | None = 720
    short_side: int | None = None
    scaler: str = "bicubic"

    def limited(self, max_width: int | None, fps: float | str) -> VideoEncode:
        return VideoEncode(
            codec=self.codec,
            profile=self.profile,
            level=self.level,
            preset=self.preset,
            crf=self.crf,
            bitrate_kbps=self.bitrate_kbps,
            maxrate_factor=self.maxrate_factor,
            bufsize_factor=self.bufsize_factor,
            gop=self.gop,
            bframes=self.bframes,
            x264_params=self.x264_params,
            tag=self.tag,
            strip_sei=self.strip_sei,
            pix_fmt=self.pix_fmt,
            colorspace=self.colorspace,
            color_primaries=self.color_primaries,
            color_trc=self.color_trc,
            color_range=self.color_range,
            timescale=self.timescale,
            fps=fps,
            max_width=max_width,
            short_side=self.short_side,
            scaler=self.scaler,
        )

    def frame_rate(self, src: Source, rng: random.Random) -> str | None:
        if self.fps == "source":
            return None
        if self.fps == "near_source":
            return _near_source(src.fps, rng)
        return str(self.fps)


class AudioEncode(BaseModel):
    model_config = ConfigDict(frozen=True)
    codec: str = "aac"
    bitrate_kbps: Value = 192
    sample_rate: int = 44100
    channels: int = 2
    bitexact: bool = False


class Container(BaseModel):
    model_config = ConfigDict(frozen=True)
    brand: str | None = None
    movflags: list[str] = ["+faststart"]
    bitexact: bool = False


class CreationTime(StrEnum):
    NOW = "now"
    RECENT = "recent"


class Tags(BaseModel):
    model_config = ConfigDict(frozen=True)
    format: dict[str, str] = Field(default_factory=dict)
    video: dict[str, str] = Field(default_factory=dict)
    audio: dict[str, str] = Field(default_factory=dict)
    creation_time: CreationTime = CreationTime.NOW
    recent_days: float = 7.0


class Patches(BaseModel):
    model_config = ConfigDict(frozen=True)
    rename_keys: dict[str, str] = Field(default_factory=dict)
    blank_compressor_name: bool = False


class Recorder(BaseModel):
    model_config = ConfigDict(frozen=True)
    profile: str
    time_zone: str = "America/New_York"
    place: Place | None = None


class Device(BaseModel):
    model_config = ConfigDict(frozen=True)
    label: str
    video: VideoEncode = VideoEncode()
    audio: AudioEncode = AudioEncode()
    container: Container = Container()
    tags: Tags = Tags()
    patches: Patches = Patches()
    recorder: Recorder | None = None

    def output_size(self, src: Source) -> Size:
        w, h = src.display_size.width, src.display_size.height
        video_item = self.video
        if video_item.short_side:
            if w < h:
                return Size(
                    width=even(video_item.short_side),
                    height=even(video_item.short_side * h / w),
                )
            return Size(
                width=even(video_item.short_side * w / h),
                height=even(video_item.short_side),
            )
        if video_item.max_width:
            out_w = min(video_item.max_width, w) // 2 * 2
            return Size(width=out_w, height=even(h * out_w / w))
        return Size(width=even(w), height=even(h))


def _near_source(source_fps: float | None, rng: random.Random) -> str:
    if not source_fps:
        return devices_constants().fallback_fps
    nearby = []
    for each_arg, each_fps in _STANDARD_RATES:
        if (
            source_fps * (1 - devices_constants().max_drop)
            <= each_fps
            <= source_fps + devices_constants().same_rate
        ):
            nearby.append((each_arg, each_fps))
    if not nearby:
        return devices_constants().fallback_fps
    for nominal, args in _NTSC_FAMILIES:
        if abs(source_fps - nominal) <= devices_constants().ntsc_tolerance:
            return rng.choice(args)
    changed = []
    for each_arg_2, each_fps_2 in nearby:
        if abs(each_fps_2 - source_fps) > devices_constants().same_rate:
            changed.append(each_arg_2)
    return rng.choice(changed or [arg for arg, _ in nearby])


def device_names() -> list[str]:
    return sorted(p.stem for p in _HERE.glob("*.json"))


@lru_cache
def load_device(name_or_path: str) -> Device:
    path = Path(name_or_path)
    if path.suffix != ".json":
        path = _HERE / f"{name_or_path}.json"
    if not path.is_file():
        msg = f"unknown device {name_or_path!r}; known: {', '.join(device_names())}"
        raise ValueError(msg)
    return Device.model_validate_json(path.read_text(encoding="utf-8"))
