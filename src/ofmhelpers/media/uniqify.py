# Copyright (C) 2026 jpkrajewski

import datetime as dt
import json
import random
from enum import StrEnum
lazy from pathlib import Path

from pydantic import BaseModel, ConfigDict

from ofmhelpers.media.constants import media_constants
from ofmhelpers.media.ffmpeg import binary, run

_DEVICE_TIME_SPREAD = dt.timedelta(days=7)

Range = tuple[float, float]


class Strength(StrEnum):
    MINIMAL = "minimal"
    MEDIUM = "medium"
    HARD = "hard"
    EXTREME = "extreme"


class MetadataMode(StrEnum):
    STRIP = "strip"
    DEVICE = "device"


class StrengthPreset(BaseModel):
    model_config = ConfigDict(frozen=True)
    speed: Range
    saturation: Range
    contrast: Range
    brightness: Range
    zoom: Range
    noise: Range
    volume: Range

    def boosted(self, factor: float) -> StrengthPreset:
        mapping = {}
        for name, value in self:
            mapping[name] = tuple(
                media_constants().neutral[name]
                + (v - media_constants().neutral[name]) * factor
                for v in value
            )
        return StrengthPreset.model_validate(
            mapping,
        )


_BASE_PRESETS: dict[Strength, StrengthPreset] = {
    Strength.MINIMAL: StrengthPreset(
        speed=(0.99, 1.01),
        saturation=(0.98, 1.03),
        contrast=(0.99, 1.02),
        brightness=(-0.01, 0.01),
        zoom=(1.0, 1.0015),
        noise=(0.0, 2.0),
        volume=(0.99, 1.01),
    ),
    Strength.MEDIUM: StrengthPreset(
        speed=(0.97, 1.03),
        saturation=(0.95, 1.08),
        contrast=(0.97, 1.05),
        brightness=(-0.02, 0.02),
        zoom=(1.0, 1.0022),
        noise=(0.0, 5.0),
        volume=(0.97, 1.03),
    ),
    Strength.HARD: StrengthPreset(
        speed=(0.94, 1.06),
        saturation=(0.92, 1.12),
        contrast=(0.94, 1.08),
        brightness=(-0.03, 0.03),
        zoom=(1.0, 1.0028),
        noise=(0.0, 9.0),
        volume=(0.94, 1.06),
    ),
    Strength.EXTREME: StrengthPreset(
        speed=(0.90, 1.10),
        saturation=(0.88, 1.18),
        contrast=(0.90, 1.12),
        brightness=(-0.05, 0.05),
        zoom=(1.0, 1.0035),
        noise=(0.0, 14.0),
        volume=(0.90, 1.10),
    ),
}


def strength_preset(strength: Strength) -> StrengthPreset:
    return _BASE_PRESETS[strength].boosted(media_constants().strength_boost)


class VariantParams(BaseModel):
    speed: float
    saturation: float
    contrast: float
    brightness: float
    zoom: float
    noise: float
    volume: float
    trim_head: float
    mirror: bool

    @classmethod
    def sample(
        cls,
        preset: StrengthPreset,
        rng: random.Random,
        mirror_pct: float,
        trim_secs: float,
    ) -> VariantParams:
        return cls(
            speed=round(rng.uniform(*preset.speed), 4),
            saturation=round(rng.uniform(*preset.saturation), 3),
            contrast=round(rng.uniform(*preset.contrast), 3),
            brightness=round(rng.uniform(*preset.brightness), 3),
            zoom=round(rng.uniform(*preset.zoom), 4),
            noise=round(rng.uniform(*preset.noise), 1),
            volume=round(rng.uniform(*preset.volume), 3),
            trim_head=round(rng.uniform(0.0, trim_secs), 3),
            mirror=rng.random() * 100.0 < mirror_pct,
        )

    def video_filter(self) -> str:
        eq = (
            f"eq=saturation={self.saturation}:contrast={self.contrast}"
            f":brightness={self.brightness}"
        )
        vf = [eq]
        if self.zoom > 1.0:
            vf.append(f"crop=trunc(iw/{self.zoom}/2)*2:trunc(ih/{self.zoom}/2)*2")
            vf.append(f"scale=trunc(iw*{self.zoom}/2)*2:trunc(ih*{self.zoom}/2)*2")
        if self.mirror:
            vf.append("hflip")
        if self.noise > 0:
            vf.append(f"noise=alls={self.noise}:allf=t")
        vf.append(f"setpts=PTS/{self.speed}")
        vf.append(f"scale='min({media_constants().max_width},trunc(iw/2)*2)':-2")
        return ",".join(vf)

    def audio_filter(self) -> str:
        af = f"atempo={self.speed}"
        if self.volume != 1.0:
            af += f",volume={self.volume}"
        return af


def has_audio(src: Path, timeout_s: int) -> bool:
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
            "json",
            str(src),
        ],
        timeout_s,
    )
    return bool(json.loads(out or "{}").get("streams"))


def _device_metadata_args(now: dt.datetime, rng: random.Random) -> list[str]:
    taken = now - rng.random() * _DEVICE_TIME_SPREAD
    iso = taken.strftime("%Y-%m-%dT%H:%M:%S.000000Z")
    return [
        "-metadata",
        "major_brand=qt  ",
        "-metadata",
        "minor_version=512",
        "-metadata",
        "compatible_brands=qt  ",
        "-metadata",
        f"creation_time={iso}",
        "-metadata:s:v:0",
        f"creation_time={iso}",
        "-metadata:s:v:0",
        "handler_name=Core Media Video",
        "-metadata:s:v:0",
        "vendor_id=FFMP",
        "-metadata:s:v:0",
        "encoder=H.264",
    ]


class VariantEncoding(BaseModel):
    model_config = ConfigDict(frozen=True)
    audio: bool
    metadata: MetadataMode
    timeout_s: int


def encode_variant(
    src: Path,
    dst: Path,
    params: VariantParams,
    encoding: VariantEncoding,
    rng: random.Random,
) -> None:
    args = [binary("ffmpeg"), "-y", "-loglevel", "error"]
    if params.trim_head > 0:
        args += ["-ss", str(params.trim_head)]
    args += [
        "-i",
        str(src),
        "-r",
        str(media_constants().uniqify_fps),
        "-vf",
        params.video_filter(),
    ]
    if encoding.audio:
        args += [
            "-filter:a",
            params.audio_filter(),
            "-c:a",
            "aac",
            "-b:a",
            media_constants().uniqify_audio_bitrate,
            "-ar",
            str(media_constants().uniqify_audio_rate),
            "-ac",
            str(media_constants().uniqify_audio_channels),
        ]
    else:
        args += ["-an"]
    args += [
        "-c:v",
        "libx264",
        "-preset",
        "fast",
        "-profile:v",
        "high",
        "-crf",
        str(media_constants().crf),
        "-pix_fmt",
        "yuv420p",
        "-map_metadata",
        "-1",
    ]
    if encoding.metadata is MetadataMode.DEVICE:
        now = dt.datetime.now(dt.UTC)
        args += _device_metadata_args(now, rng)
        args += ["-movflags", "+faststart+use_metadata_tags"]
    else:
        args += ["-movflags", "+faststart"]
    args.append(str(dst))
    run(args, encoding.timeout_s)


def generate_variants(  # noqa: PLR0913, PLR0917
    src: Path,
    out_dir: Path,
    stem: str,
    copies: int,
    strength: Strength,
    mirror_pct: float,
    trim_secs: float,
    metadata: MetadataMode,
    timeout_s: int,
    seed: int | None = None,
) -> list[Path]:
    rng = random.Random(seed)
    preset = strength_preset(strength)
    audio = has_audio(src, timeout_s)
    encoding = VariantEncoding(audio=audio, metadata=metadata, timeout_s=timeout_s)
    outputs = []
    for index in range(1, copies + 1):
        params = VariantParams.sample(preset, rng, mirror_pct, trim_secs)
        dst = out_dir / f"{stem}_{index:03d}.mp4"
        encode_variant(src, dst, params, encoding, rng)
        outputs.append(dst)
    return outputs
