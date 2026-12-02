# Copyright (C) 2026 jpkrajewski

import datetime as dt
import json
import mmap
import random
lazy from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from ofmhelpers.media.constants import media_constants
from ofmhelpers.media.ffmpeg import binary, run
from ofmhelpers.media.size import Size

Range = tuple[float, float]

_JITTER_SATURATION: Range = (0.949, 1.0816)
_JITTER_CONTRAST: Range = (0.9694, 1.051)
_JITTER_BRIGHTNESS: Range = (-0.0204, 0.0204)
_JITTER_ZOOM: Range = (1.0, 1.0022)
_JITTER_NOISE: Range = (0.0, 5.1)
_JITTER_VOLUME: Range = (0.9694, 1.0306)


def _even(v: float) -> int:
    return int(v / 2) * 2


class SourceInfo(BaseModel):
    model_config = ConfigDict(frozen=True)
    duration: float
    width: int
    height: int
    has_audio: bool

    @classmethod
    def from_ffprobe(cls, out: str) -> SourceInfo:
        probe = json.loads(out)
        streams = probe.get("streams", [])
        video = next(s for s in streams if s["codec_type"] == "video")
        return cls(
            duration=float(probe["format"]["duration"]),
            width=video["width"],
            height=video["height"],
            has_audio=any(s["codec_type"] == "audio" for s in streams),
        )

    def size_4k(self) -> Size:
        if self.width > self.height:
            return Size(
                width=_even(media_constants().short_side_4k * self.width / self.height),
                height=media_constants().short_side_4k,
            )
        return Size(
            width=media_constants().short_side_4k,
            height=_even(media_constants().short_side_4k * self.height / self.width),
        )


class Jitter(BaseModel):
    model_config = ConfigDict(frozen=True)
    saturation: float
    contrast: float
    brightness: float
    zoom: float
    noise: float
    volume: float

    @classmethod
    def sample(cls, rng: random.Random) -> Jitter:
        return cls(
            saturation=round(rng.uniform(*_JITTER_SATURATION), 3),
            contrast=round(rng.uniform(*_JITTER_CONTRAST), 3),
            brightness=round(rng.uniform(*_JITTER_BRIGHTNESS), 3),
            zoom=round(rng.uniform(*_JITTER_ZOOM), 4),
            noise=round(rng.uniform(*_JITTER_NOISE), 1),
            volume=round(rng.uniform(*_JITTER_VOLUME), 3),
        )


class CapcutPreset(BaseModel):
    model_config = ConfigDict(frozen=True)
    scale: float = Field(100.0, ge=100.0, le=400.0)
    move_down: float = Field(0.0, ge=-50.0, le=50.0)
    exposure: float = Field(0.0, ge=-50.0, le=50.0)
    contrast: float = Field(0.0, ge=-50.0, le=50.0)
    sharpen: float = Field(0.0, ge=0.0, le=100.0)
    particles: float = Field(0.0, ge=0.0, le=100.0)
    speed: float = Field(0.0, ge=-50.0, le=100.0)
    trim_head: float = Field(0.0, ge=0.0)
    trim_tail: float = Field(0.0, ge=0.0)
    mirror: bool = False

    @property
    def tempo(self) -> float:
        return 1.0 + self.speed / 100.0

    def mirrored(self, *, mirror: bool) -> CapcutPreset:
        return CapcutPreset(
            scale=self.scale,
            move_down=self.move_down,
            exposure=self.exposure,
            contrast=self.contrast,
            sharpen=self.sharpen,
            particles=self.particles,
            speed=self.speed,
            trim_head=self.trim_head,
            trim_tail=self.trim_tail,
            mirror=mirror,
        )

    def crop(self, src: SourceInfo, zoom: float) -> str:
        z = self.scale / 100.0 * zoom
        w, h = _even(src.width / z), _even(src.height / z)
        even = _even((src.width - w) / 2)
        even_item = (src.height - h) / 2 - src.height * self.move_down / 100.0
        even_item = _even(min(max(even_item, 0.0), src.height - h))
        return f"crop={w}:{h}:{even}:{even_item}"

    def video_filter(self, src: SourceInfo, jitter: Jitter) -> str:
        out = src.size_4k()
        gamma = 1.0 + self.contrast * media_constants().contrast_gamma_per_unit
        saturation = (
            1.0 + self.contrast * media_constants().contrast_saturation_per_unit
        ) * jitter.saturation
        eq = (
            f"eq=contrast={jitter.contrast}:brightness={jitter.brightness}"
            f":saturation={saturation:.4f}:gamma={gamma:.4f}"
        )
        vf = ["hflip"] if self.mirror else []
        vf += [self.crop(src, jitter.zoom), eq]
        if jitter.noise:
            vf.append(f"noise=alls={jitter.noise:g}:allf=t")
        if self.exposure:
            stops = self.exposure * media_constants().exposure_stops_per_unit
            vf.append(f"exposure=exposure={stops:.4f}")
        vf.append(f"scale={out.width}:{out.height}:flags=lanczos")
        if self.sharpen:
            vf.append(
                f"unsharp=5:5:{self.sharpen * media_constants().sharpen_per_unit:.4f}",
            )
        if self.particles:
            grain = self.particles * media_constants().particles_grain_per_unit
            vf.append(f"format=yuv420p,noise=alls={grain:g}:allf=t")
        vf.append(f"setpts=PTS/{self.tempo:g}")
        vf.append("format=yuv420p")
        return ",".join(vf)

    def audio_filter(self, jitter: Jitter) -> str:
        return f"atempo={self.tempo:g},volume={jitter.volume}"


DEFAULT_PRESET = CapcutPreset(
    scale=110,
    move_down=2,
    exposure=-3,
    contrast=5,
    sharpen=15,
    particles=10,
    speed=3,
    trim_head=0.3,
    trim_tail=0.3,
)


def probe(src: Path, timeout_s: int) -> SourceInfo:
    out = run(
        [
            binary("ffprobe"),
            "-v",
            "error",
            "-show_entries",
            "stream=codec_type,width,height:format=duration",
            "-of",
            "json",
            str(src),
        ],
        timeout_s,
    )
    return SourceInfo.from_ffprobe(out)


def capcut_metadata_args(now: dt.datetime) -> list[str]:
    iso = now.strftime("%Y-%m-%dT%H:%M:%S.000000Z")
    args = ["-map_metadata", "-1", "-fflags", "+bitexact"]
    args += ["-flags:v", "+bitexact", "-flags:a", "+bitexact"]
    args += ["-brand", "isom"]
    tags = {
        "creation_time": iso,
        **media_constants().capcut_format_tags,
        media_constants().placeholder_key.decode(): media_constants().capcut_encoder,
    }
    for key, value in tags.items():
        args += ["-metadata", f"{key}={value}"]
    for stream, handler in media_constants().capcut_handlers.items():
        args += [
            f"-metadata:s:{stream}:0",
            f"handler_name={handler}",
            f"-metadata:s:{stream}:0",
            f"creation_time={iso}",
        ]
    return [*args, "-movflags", "+faststart+use_metadata_tags"]


def _encode_args(src: SourceInfo, preset: CapcutPreset, jitter: Jitter) -> list[str]:
    args = ["-vf", preset.video_filter(src, jitter)]
    if src.has_audio:
        args += ["-filter:a", preset.audio_filter(jitter)]
    return [
        *args,
        "-r",
        media_constants().fps,
        "-c:v",
        "libx264",
        "-preset",
        media_constants().x264_preset,
        "-b:v",
        media_constants().video_bitrate,
        "-maxrate:v",
        media_constants().video_maxrate,
        "-bufsize:v",
        media_constants().video_bufsize,
        "-x264-params",
        media_constants().x264_params,
        "-profile:v",
        "main",
        "-level:v",
        "5.1",
        "-tag:v",
        "avc1",
        "-bsf:v",
        media_constants().drop_sei,
        "-colorspace",
        "bt709",
        "-color_primaries",
        "bt709",
        "-color_trc",
        "bt709",
        "-color_range",
        "tv",
        "-video_track_timescale",
        media_constants().timescale,
        "-c:a",
        "aac",
        "-b:a",
        media_constants().audio_bitrate,
        "-ar",
        media_constants().audio_rate,
        "-ac",
        media_constants().audio_channels,
    ]


def apply_preset(
    src: Path,
    dst: Path,
    preset: CapcutPreset,
    timeout_s: int,
    seed: int | None = None,
) -> Jitter:
    info = probe(src, timeout_s)
    keep = info.duration - preset.trim_head - preset.trim_tail
    if keep <= 0:
        msg = f"{src.name} is {info.duration:.2f}s, shorter than the trims"
        raise ValueError(msg)
    jitter = Jitter.sample(random.Random(seed))
    run(
        [
            binary("ffmpeg"),
            "-y",
            "-loglevel",
            "error",
            "-ss",
            f"{preset.trim_head:g}",
            "-t",
            f"{keep:.3f}",
            "-i",
            str(src),
            *_encode_args(info, preset, jitter),
            *capcut_metadata_args(dt.datetime.now(dt.UTC)),
            str(dst),
        ],
        timeout_s,
    )
    with dst.open("r+b") as f, mmap.mmap(f.fileno(), 0) as m:
        _rename_encoder_key(m)
        _clear_compressor_name(m)
    return jitter


def _find(m: mmap.mmap, needle: bytes, start: int = 0) -> int:
    find = m.find(needle, start)
    if find < 0:
        msg = f"{needle!r} not found in the encoded file"
        raise RuntimeError(msg)
    return find


def _rename_encoder_key(m: mmap.mmap) -> None:
    start = _find(m, b"mdta" + media_constants().placeholder_key) + len(b"mdta")
    m[start : start + len(media_constants().encoder_key)] = (
        media_constants().encoder_key
    )


def _clear_compressor_name(m: mmap.mmap) -> None:
    entry = _find(m, b"avc1", _find(m, b"stsd"))
    start = entry + len(b"avc1") + media_constants().compressor_name_offset
    m[start : start + media_constants().compressor_name_len] = bytes(
        media_constants().compressor_name_len,
    )
