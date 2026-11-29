# Copyright (C) 2026 jpkrajewski

import json
import subprocess
lazy from pathlib import Path

import pytest

from ofmhelpers.features.clone_long import page
from ofmhelpers.features.clone_long.domain.models import (
    JobRecord,
    PiecePlan,
    ProviderCapabilities,
    Shape,
    VideoRequest,
)
from ofmhelpers.features.clone_long.domain.planner import VideoPlanner
from ofmhelpers.features.clone_long.infrastructure import ffmpeg
from ofmhelpers.features.clone_long.infrastructure.ffmpeg import VideoTools
from ofmhelpers.features.clone_long.pricing import Rate

pytestmark = pytest.mark.slow

TOOLS = VideoTools(timeout_s=60)


def _piece(start: float, duration: float) -> PiecePlan:
    return PiecePlan(
        index=0,
        start=start,
        duration=duration,
        provider_duration=round(duration),
    )


def _plan_pieces(seconds: float) -> tuple[PiecePlan, ...]:
    capabilities = ProviderCapabilities(
        max_reference_duration=15,
        min_duration=1,
        max_duration=15,
        supported_resolutions=("720P",),
        supported_aspect_ratios=("16:9",),
        supports_audio=True,
        supports_chaining=True,
        supports_idempotency=False,
    )
    request = VideoRequest(
        provider="kie",
        model="kie:wan/3-0-video",
        prompt="p",
        source_image="/x/face.png",
        source_video="/x/src.mp4",
        width=64,
        height=36,
        duration=seconds,
        resolution="720P",
    )
    rate = Rate(credits_per_s={"720P": 32.78}, usd_per_credit=0.005)
    return VideoPlanner(capabilities, rate).plan(request).pieces


def _clip(
    dest: Path,
    seconds: float,
    *,
    size="64x36",
    audio=False,
    colour="red",
) -> Path:
    inputs = ["-f", "lavfi", "-i", f"color=c={colour}:size={size}:rate=10:d={seconds}"]
    if audio:
        inputs += ["-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds}"]
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-loglevel",
            "error",
            *inputs,
            "-pix_fmt",
            "yuv420p",
            str(dest),
        ],
        check=True,
    )
    return dest


def _probe(path: Path) -> dict:
    out = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "stream=codec_type,width,height",
            "-of",
            "json",
            str(path),
        ],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    size: tuple[int, int] | None = None
    audio = False
    for stream in json.loads(out)["streams"]:
        if stream["codec_type"] == "video":
            size = (stream["width"], stream["height"])
        audio = audio or stream["codec_type"] == "audio"
    assert size is not None, f"{path.name} has no picture"
    return {"size": size, "audio": audio}


def _rgb(path: Path, at: float = 0) -> tuple[int, int, int]:
    raw = subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-ss",
            str(at),
            "-i",
            str(path),
            "-frames:v",
            "1",
            "-vf",
            "scale=1:1,format=rgb24",
            "-f",
            "rawvideo",
            "-",
        ],
        check=True,
        capture_output=True,
    ).stdout
    return raw[0], raw[1], raw[2]


def test_cut_gives_exactly_that_piece(tmp_path):
    src = _clip(tmp_path / "src.mp4", 20, audio=True)

    piece = TOOLS.cut(src, _piece(7, 6.5), tmp_path / "p.mp4")

    assert TOOLS.length(piece) == pytest.approx(6.5, abs=0.15)
    assert _probe(piece)["audio"] is True
    assert not (tmp_path / "p.part.mp4").exists()


def test_a_plans_pieces_add_up_to_the_source(tmp_path):
    src = _clip(tmp_path / "src.mp4", 32)

    total = 0.0
    for piece in _plan_pieces(32):
        cut = TOOLS.cut(src, piece, tmp_path / f"p{piece.index}.mp4")
        total += TOOLS.length(cut)

    assert total == pytest.approx(32, abs=0.3)


@pytest.mark.parametrize("size", ["1280x720", "720x1280", "640x640"])
def test_cut_and_join_keep_the_pictures_shape(tmp_path, size):
    src = _clip(tmp_path / "src.mp4", 4, size=size)
    parts = [
        TOOLS.cut(src, _piece(0, 2), tmp_path / "a.mp4"),
        TOOLS.cut(src, _piece(2, 2), tmp_path / "b.mp4"),
    ]

    width_text, height_text = size.split("x")
    shape = Shape(width=int(width_text), height=int(height_text))
    out = TOOLS.join(parts, tmp_path / "out.mp4", shape, tmp_path / "work")

    assert _probe(out)["size"] == (shape.width, shape.height)
    assert TOOLS.shape(out) == shape


def _coloured(
    tmp_path: Path,
    colours: list[str],
    seconds: float,
    *,
    audio: bool = False,
) -> list[Path]:
    parts: list[Path] = []
    for index, colour in enumerate(colours):
        dest = tmp_path / f"g{index}.mp4"
        parts.append(_clip(dest, seconds, audio=audio, colour=colour))
    return parts


def _names(folder: Path) -> list[str]:
    names: list[str] = []
    for path in folder.iterdir():
        name = path.name
        names.append(name)
    return names


@pytest.mark.parametrize("audio", [False, True])
def test_join_plays_the_parts_one_after_another_silent(tmp_path, audio):
    parts = _coloured(tmp_path, ["red", "green", "blue"], 2, audio=audio)

    out = TOOLS.join(
        parts,
        tmp_path / "out" / "joined.mp4",
        Shape(width=16, height=9),
        tmp_path / "work",
    )

    assert TOOLS.length(out) == pytest.approx(6, abs=0.2)
    assert _probe(out)["audio"] is False
    assert _names(out.parent) == ["joined.mp4"]


@pytest.mark.parametrize("colour_match", [False, True])
def test_join_keeps_the_pieces_sound_when_asked(tmp_path, colour_match):
    parts = _coloured(tmp_path, ["red", "red"], 2, audio=True)
    tools = VideoTools(60, colour_match=colour_match, audio=True)

    out = tools.join(
        parts,
        tmp_path / "out" / "joined.mp4",
        Shape(width=16, height=9),
        tmp_path / "work",
    )

    assert _probe(out)["audio"] is True
    assert tools.length(out) == pytest.approx(4, abs=0.2)


def test_colour_match_pulls_every_piece_to_the_first_pieces_colour(tmp_path):
    parts = [
        _clip(tmp_path / "first.mp4", 2, colour="0x808080"),
        _clip(tmp_path / "second.mp4", 2, colour="0x8c7464"),
    ]

    out = VideoTools(60, colour_match=True).join(
        parts,
        tmp_path / "out" / "joined.mp4",
        Shape(width=16, height=9),
        tmp_path / "work",
    )

    first, second = _rgb(out, 0.5), _rgb(out, 3)
    for first_channel, second_channel in zip(first, second, strict=True):
        assert abs(first_channel - second_channel) <= 6
    assert _names(out.parent) == ["joined.mp4"]
    assert _names(tmp_path / "work") == []


def test_colour_match_never_pushes_a_dark_piece_to_white(tmp_path):
    parts = [
        _clip(tmp_path / "first.mp4", 2, colour="0x787878"),
        _clip(tmp_path / "dark.mp4", 2, colour="0x0a0a0a"),
    ]

    out = VideoTools(60, colour_match=True).join(
        parts,
        tmp_path / "joined.mp4",
        Shape(width=16, height=9),
        tmp_path / "work",
    )

    assert max(_rgb(out, 3)) < 30


def test_colour_match_writes_its_copies_only_in_the_runs_work_folder(
    tmp_path,
    monkeypatch,
):
    written: list[Path] = []
    real_write = VideoTools._write

    def write(self, args, dest):
        written.append(dest)
        return real_write(self, args, dest)

    monkeypatch.setattr(VideoTools, "_write", write)
    parts = _coloured(tmp_path, ["red", "green", "blue"], 1)
    out_dir = tmp_path / "shared-out"

    out = VideoTools(60, colour_match=True).join(
        parts,
        out_dir / "joined.mp4",
        Shape(width=16, height=9),
        work=tmp_path / "job1",
    )

    outside: list[Path] = []
    for dest in written:
        inside = dest.parent == tmp_path / "job1"
        if not inside:
            outside.append(dest)
    assert outside == [out]
    assert len(written) == 3


def test_a_colour_match_failing_part_way_leaves_nothing_behind(tmp_path):
    good = _clip(tmp_path / "good.mp4", 1)
    broken = tmp_path / "broken.mp4"
    broken.write_bytes(b"not a video")

    with pytest.raises(RuntimeError, match="ffmpeg failed") as caught:
        VideoTools(60, colour_match=True).join(
            [good, good, broken],
            tmp_path / "o" / "out.mp4",
            Shape(width=16, height=9),
            work=tmp_path / "work",
        )

    assert "rawvideo" not in str(caught.value)
    assert _names(tmp_path / "work") == []
    assert not (tmp_path / "o").exists()


def test_without_colour_match_each_piece_keeps_its_own_colour(tmp_path):
    parts = [
        _clip(tmp_path / "first.mp4", 2, colour="0x808080"),
        _clip(tmp_path / "second.mp4", 2, colour="0x8c7464"),
    ]

    out = TOOLS.join(
        parts,
        tmp_path / "joined.mp4",
        Shape(width=16, height=9),
        work=tmp_path / "w",
    )

    assert _rgb(out, 3)[2] < _rgb(out, 0.5)[2] - 20


def test_last_frame_is_the_videos_very_last_frame(tmp_path):
    video = tmp_path / "video.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            (
                "color=c=red:size=64x36:rate=10:d=2,"
                "drawbox=color=blue:t=fill:enable='gte(t,1.9)'"
            ),
            "-pix_fmt",
            "yuv420p",
            str(video),
        ],
        check=True,
    )

    frame = TOOLS.last_frame(video, tmp_path / "chain" / "last.png")

    assert frame == tmp_path / "chain" / "last.png"
    red, _, blue = _rgb(frame)
    assert blue > 200
    assert red < 50


def test_a_last_frame_cut_off_mid_write_leaves_no_frame_to_reuse(tmp_path, monkeypatch):
    def dies_mid_write(args: list[str], timeout_s: int) -> str:
        del timeout_s
        Path(args[-1]).write_bytes(b"half a png")
        msg = "ffmpeg was killed"
        raise RuntimeError(msg)

    monkeypatch.setattr(ffmpeg, "run", dies_mid_write)
    chain = tmp_path / "chain"

    with pytest.raises(RuntimeError, match="killed"):
        TOOLS.last_frame(tmp_path / "video.mp4", chain / "chain_0.png")

    assert list(chain.iterdir()) == []


def test_a_joined_video_removed_while_its_card_renders_shows_unversioned(
    tmp_path,
    monkeypatch,
):
    monkeypatch.setattr(Path, "is_file", lambda self: True)
    workflow = JobRecord(
        id="gone",
        request=VideoRequest(
            provider="kie",
            model="kie:wan/3-0-video",
            prompt="p",
            source_image="/x/face.png",
            source_video="/x/src.mp4",
            width=64,
            height=36,
            duration=4,
            resolution="720P",
        ),
        output_path=str(tmp_path / "removed.mp4"),
    )

    assert page._joined_at(workflow) == 0


def test_join_takes_names_with_quotes_and_spaces(tmp_path):
    parts: list[Path] = []
    for index in range(2):
        part = _clip(tmp_path / f"it's part {index}.mp4", 1)
        parts.append(part)
    out = TOOLS.join(
        parts,
        tmp_path / "o.mp4",
        Shape(width=16, height=9),
        work=tmp_path / "w",
    )
    assert TOOLS.length(out) == pytest.approx(2, abs=0.2)


def test_a_failed_join_leaves_nothing_behind(tmp_path):
    first = _clip(tmp_path / "first.mp4", 1)

    with pytest.raises(RuntimeError, match="ffmpeg failed"):
        TOOLS.join(
            [first, tmp_path / "missing.mp4"],
            tmp_path / "o" / "out.mp4",
            Shape(width=64, height=36),
            work=tmp_path / "work",
        )
    assert _names(tmp_path / "o") == []
    assert _names(tmp_path / "work") == []


def test_join_fits_pieces_of_a_near_ratio_into_the_sources_exact_shape(tmp_path):
    parts: list[Path] = []
    for index in range(2):
        part = _clip(tmp_path / f"p{index}.mp4", 1, size="768x1024")
        parts.append(part)

    out = TOOLS.join(
        parts,
        tmp_path / "out.mp4",
        Shape(width=1080, height=1350),
        work=tmp_path / "work",
    )

    assert _probe(out)["size"] == (818, 1024)


def test_shape_reads_a_sideways_phone_video_as_it_plays(tmp_path):
    flat = _clip(tmp_path / "flat.mp4", 1, size="64x36")
    turned = tmp_path / "turned.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-loglevel",
            "error",
            "-display_rotation",
            "90",
            "-i",
            str(flat),
            "-c",
            "copy",
            str(turned),
        ],
        check=True,
    )
    assert TOOLS.shape(flat) == Shape(width=64, height=36)
    assert TOOLS.shape(turned) == Shape(width=36, height=64)


def test_cut_scales_a_piece_to_the_size_given(tmp_path):
    src = _clip(tmp_path / "src.mp4", 4, size="128x72")

    piece = TOOLS.cut(
        src,
        _piece(1, 2),
        tmp_path / "p.mp4",
        Shape(width=64, height=36),
    )

    assert _probe(piece)["size"] == (64, 36)
    assert TOOLS.length(piece) == pytest.approx(2, abs=0.15)


def test_join_reads_many_pieces_of_any_size_into_one_shape(tmp_path):
    looks = [("64x36", "red"), ("128x72", "green"), ("48x64", "blue")] * 4
    parts: list[Path] = []
    for index, (size, colour) in enumerate(looks):
        parts.append(_clip(tmp_path / f"p{index}.mp4", 1, size=size, colour=colour))

    out = TOOLS.join(
        parts,
        tmp_path / "o" / "out.mp4",
        Shape(width=16, height=9),
        work=tmp_path / "work",
    )

    assert _probe(out)["size"] == (64, 36)
    assert TOOLS.length(out) == pytest.approx(12, abs=0.3)
    assert _names(out.parent) == ["out.mp4"]
    assert _names(tmp_path / "work") == []


def test_a_broken_piece_fails_the_join_instead_of_ending_it_early(tmp_path):
    first = _clip(tmp_path / "first.mp4", 2)
    broken = tmp_path / "broken.mp4"
    broken.write_bytes(b"not a video")

    with pytest.raises(RuntimeError, match="ffmpeg failed"):
        TOOLS.join(
            [first, broken, first],
            tmp_path / "o" / "out.mp4",
            Shape(width=16, height=9),
            work=tmp_path / "work",
        )
    assert _names(tmp_path / "o") == []
