# Copyright (C) 2026 jpkrajewski

import json
import random
import re
import subprocess
lazy from pathlib import Path

import pytest

from ofmhelpers.media import mov_atoms
from ofmhelpers.media.capcut import (
    DEFAULT_PRESET,
    CapcutPreset,
    Jitter,
    SourceInfo,
    apply_preset,
)
from ofmhelpers.media.size import Size

PORTRAIT = SourceInfo(duration=9.0, width=720, height=1280, has_audio=True)
NEUTRAL = Jitter(
    saturation=1.0,
    contrast=1.0,
    brightness=0.0,
    zoom=1.0,
    noise=0.0,
    volume=1.0,
)


def _write_clip(dest: Path, size: str, seconds: float) -> Path:
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            f"testsrc=size={size}:duration={seconds}:rate=30",
            "-f",
            "lavfi",
            "-i",
            f"sine=duration={seconds}",
            "-shortest",
            "-pix_fmt",
            "yuv420p",
            "-metadata",
            "title=source",
            str(dest),
        ],
        check=True,
        capture_output=True,
    )
    return dest


def _probe(path: Path, entries: str) -> dict:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", entries, "-of", "json", str(path)],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    return json.loads(out)


def test_default_preset_maps_every_slider():
    vf = DEFAULT_PRESET.video_filter(PORTRAIT, NEUTRAL)
    assert "saturation=1.0556:gamma=1.0250" in vf
    assert "exposure=exposure=-0.0200" in vf
    assert "scale=2160:3840:flags=lanczos" in vf
    assert "unsharp=5:5:0.3000" in vf
    assert "noise=alls=1:allf=t" in vf
    assert "setpts=PTS/1.03" in vf
    assert DEFAULT_PRESET.audio_filter(NEUTRAL) == "atempo=1.03,volume=1.0"


def test_crop_zooms_110_and_moves_the_picture_down():
    assert DEFAULT_PRESET.crop(PORTRAIT, zoom=1.0) == "crop=654:1162:32:32"


def test_crop_offset_is_clamped_inside_the_frame():
    preset = CapcutPreset(scale=110, move_down=50)
    assert preset.crop(PORTRAIT, zoom=1.0) == "crop=654:1162:32:0"


def test_jitter_grain_goes_in_before_exposure_and_upscale():
    jitter = Jitter(
        saturation=1.0,
        contrast=1.0,
        brightness=0.0,
        zoom=1.0,
        noise=2.5,
        volume=1.0,
    )
    vf = DEFAULT_PRESET.video_filter(PORTRAIT, jitter)
    assert vf.index("noise=alls=2.5") < vf.index("exposure=") < vf.index("scale=")


def test_jitter_stays_inside_the_medium_ranges():
    for seed in range(50):
        j = Jitter.sample(random.Random(seed))  # noqa: S311 - test jitter
        assert 0.949 <= j.saturation <= 1.0816
        assert 1.0 <= j.zoom <= 1.0022
        assert 0.0 <= j.noise <= 5.1


def test_landscape_goes_to_3840x2160():
    landscape = SourceInfo(duration=9.0, width=1280, height=720, has_audio=True)
    assert landscape.size_4k() == Size(width=3840, height=2160)


def test_out_of_range_slider_rejected():
    with pytest.raises(ValueError, match="exposure"):
        CapcutPreset(exposure=51)


def test_trims_longer_than_the_clip_are_rejected(tmp_path: Path):
    src = _write_clip(tmp_path / "in.mp4", "320x240", 0.5)
    with pytest.raises(ValueError, match="shorter than the trims"):
        apply_preset(src, tmp_path / "out.mp4", DEFAULT_PRESET, timeout_s=60)


@pytest.mark.slow
@pytest.mark.heavy
def test_apply_preset_encodes_like_capcut_4k(tmp_path: Path):
    src = _write_clip(tmp_path / "in.mp4", "720x1280", 2.0)
    dst = tmp_path / "out.mp4"
    apply_preset(src, dst, DEFAULT_PRESET, timeout_s=120, seed=1)
    probe = _probe(
        dst,
        "stream=codec_type,codec_name,codec_tag_string,profile,level,has_b_frames,"
        "r_frame_rate,color_primaries,sample_rate,channels,width,height"
        ":format=duration",
    )
    video = next(s for s in probe["streams"] if s["codec_type"] == "video")
    audio = next(s for s in probe["streams"] if s["codec_type"] == "audio")
    assert (video["width"], video["height"]) == (2160, 3840)
    assert (video["codec_name"], video["codec_tag_string"]) == ("h264", "avc1")
    assert video["profile"] == "Main"
    assert video["level"] == 51
    assert video["has_b_frames"] == 0
    assert video["r_frame_rate"] == "60000/1001"
    assert video["color_primaries"] == "bt709"
    assert (audio["sample_rate"], audio["channels"]) == ("44100", 2)
    expected = (2.0 - 0.6) / 1.03
    assert float(probe["format"]["duration"]) == pytest.approx(expected, abs=0.05)


@pytest.mark.heavy
def test_apply_preset_writes_capcut_tags(tmp_path: Path):
    src = _write_clip(tmp_path / "in.mp4", "320x240", 1.0)
    dst = tmp_path / "out.mp4"
    apply_preset(src, dst, DEFAULT_PRESET, timeout_s=60)
    probe = _probe(dst, "format_tags:stream_tags")
    tags = probe["format"]["tags"]
    assert tags["major_brand"] == "isom"
    assert tags["compatible_brands"] == "isomiso2avc1mp41"
    assert tags["te_is_reencode"] == "1"
    assert tags["Hw"] == "1"
    assert tags["bitrate"] == "55000000"
    assert tags["encoder"] == "Lavf61.1.100"
    assert "title" not in tags
    assert "zzcodec" not in tags
    handlers = {s["tags"]["handler_name"] for s in probe["streams"]}
    assert handlers == {"VideoHandler", "SoundHandler"}
    assert all("encoder" not in s["tags"] for s in probe["streams"])
    data = dst.read_bytes()
    assert re.search(rb"x264 - core \d+", data) is None
    moov = mov_atoms.Atom(type=b"file", children=mov_atoms.parse(data)).child(b"moov")
    assert moov is not None
    metadata = moov.to_bytes()
    assert b"x264" not in metadata
    assert b"Lavc" not in metadata


@pytest.mark.heavy
def test_apply_preset_handles_a_silent_clip(tmp_path: Path):
    src = tmp_path / "in.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc=size=320x240:duration=1:rate=30",
            "-pix_fmt",
            "yuv420p",
            str(src),
        ],
        check=True,
        capture_output=True,
    )
    dst = tmp_path / "out.mp4"
    apply_preset(src, dst, DEFAULT_PRESET, timeout_s=60)
    streams = _probe(dst, "stream=codec_type")["streams"]
    assert [s["codec_type"] for s in streams] == ["video"]


def test_mirror_flips_before_the_crop():
    preset = CapcutPreset(
        scale=110,
        move_down=2,
        exposure=-3,
        contrast=5,
        sharpen=15,
        particles=10,
        speed=3,
        trim_head=0.3,
        trim_tail=0.3,
        mirror=True,
    )
    assert preset.video_filter(PORTRAIT, NEUTRAL).startswith("hflip,crop=")
    assert "hflip" not in DEFAULT_PRESET.video_filter(PORTRAIT, NEUTRAL)
