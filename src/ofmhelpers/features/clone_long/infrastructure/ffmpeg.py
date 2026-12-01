# Copyright (C) 2026 jpkrajewski

lazy from pathlib import Path

from pydantic import BaseModel, ConfigDict

from ofmhelpers.features.clone_long.constants import clone_long_constants
from ofmhelpers.features.clone_long.domain.models import Shape
from ofmhelpers.media.ffmpeg import binary, run, run_bytes
from ofmhelpers.media.video_probe import duration_s
lazy from ofmhelpers.features.clone_long.domain.models import PiecePlan


class VideoTools:
    def __init__(
        self,
        timeout_s: int,
        *,
        colour_match: bool = False,
        audio: bool = False,
    ) -> None:
        self.timeout_s = timeout_s
        self.colour_match = colour_match
        self.audio = audio

    def length(self, src: Path) -> float:
        return duration_s(src, self.timeout_s)

    def shape(self, src: Path) -> Shape:
        out = run(
            [
                binary("ffprobe"),
                "-v",
                "error",
                "-select_streams",
                "v:0",
                "-show_entries",
                "stream=width,height:stream_side_data=rotation",
                "-of",
                "default=noprint_wrappers=1",
                str(src),
            ],
            self.timeout_s,
        )
        found: dict[str, str] = {}
        for line in out.splitlines():
            if "=" in line:
                name, value = line.split("=", 1)
                found[name] = value
        width, height = int(found["width"]), int(found["height"])
        rotation = abs(int(float(found.get("rotation", "0"))))
        if rotation % 180 == clone_long_constants().sideways_degrees:
            width, height = height, width
        return Shape(width=width, height=height)

    def cut(
        self,
        src: Path,
        piece: PiecePlan,
        dest: Path,
        size: Shape | None = None,
    ) -> Path:
        scale = ["-vf", f"scale={size.width}:{size.height},setsar=1"] if size else []
        return self._write(
            [
                "-ss",
                f"{piece.start:.3f}",
                "-i",
                str(src),
                "-t",
                f"{piece.duration:.3f}",
                *scale,
                *clone_long_constants().encode,
                "-c:a",
                "aac",
            ],
            dest,
        )

    def last_frame(self, src: Path, dest: Path) -> Path:
        dest.parent.mkdir(parents=True, exist_ok=True)
        part = dest.with_suffix(".part.png")
        try:
            run(
                [
                    binary("ffmpeg"),
                    "-y",
                    "-loglevel",
                    "error",
                    "-sseof",
                    clone_long_constants().last_frame_from_end_s,
                    "-i",
                    str(src),
                    "-update",
                    "1",
                    str(part),
                ],
                self.timeout_s,
            )
            part.replace(dest)
        finally:
            part.unlink(missing_ok=True)
        return dest

    def join(self, parts: list[Path], dest: Path, shape: Shape, work: Path) -> Path:
        size = shape.size_at(self.shape(parts[0]).height)
        width, height = size.width, size.height
        fit = (
            f"scale={width}:{height}:force_original_aspect_ratio=decrease,"
            f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,setsar=1"
        )
        sound = ["-c:a", "aac", "-b:a", "192k"] if self.audio else ["-an"]
        listing = work / "join.txt"
        matched: list[Path] = []
        if self.colour_match:
            for index in range(1, len(parts)):
                name = f"cm_{index:03d}.mp4"
                matched.append(work / name)
        try:
            if matched:
                parts = [parts[0], *self._colour_matched(parts, matched)]
            work.mkdir(parents=True, exist_ok=True)
            lines: list[str] = []
            for part in parts:
                line = f"file '{_quoted(part)}'\n"
                lines.append(line)
            listing.write_text("".join(lines))
            return self._write(
                [
                    "-xerror",
                    "-f",
                    "concat",
                    "-safe",
                    "0",
                    "-i",
                    str(listing),
                    "-vf",
                    fit,
                    *sound,
                    *clone_long_constants().encode,
                ],
                dest,
            )
        finally:
            listing.unlink(missing_ok=True)
            for made in matched:
                made.unlink(missing_ok=True)

    def _mean_rgb(self, src: Path) -> _Rgb:
        raw = run_bytes(
            [
                binary("ffmpeg"),
                "-v",
                "error",
                "-i",
                str(src),
                "-vf",
                "scale=1:1,format=rgb24",
                "-f",
                "rawvideo",
                "-",
            ],
            self.timeout_s,
        )
        count = max(1, len(raw) // 3)
        return _Rgb(
            red=sum(raw[0::3]) / count,
            green=sum(raw[1::3]) / count,
            blue=sum(raw[2::3]) / count,
        )

    def _colour_matched(self, parts: list[Path], dests: list[Path]) -> list[Path]:
        reference = self._mean_rgb(parts[0])
        keep = ["-c:a", "copy"] if self.audio else ["-an"]
        for part, dest in zip(parts[1:], dests, strict=True):
            gains = reference.gains_to(self._mean_rgb(part))
            self._write(
                [
                    "-i",
                    str(part),
                    "-vf",
                    f"colorchannelmixer={gains},format=yuv420p",
                    *keep,
                    *clone_long_constants().encode,
                ],
                dest,
            )
        return dests

    def _write(self, args: list[str], dest: Path) -> Path:
        dest.parent.mkdir(parents=True, exist_ok=True)
        part = dest.with_suffix(".part.mp4")
        try:
            run(
                [
                    binary("ffmpeg"),
                    "-y",
                    "-loglevel",
                    "error",
                    *args,
                    "-movflags",
                    "+faststart",
                    str(part),
                ],
                self.timeout_s,
            )
            part.replace(dest)
        finally:
            part.unlink(missing_ok=True)
        return dest


class _Rgb(BaseModel):
    model_config = ConfigDict(frozen=True)
    red: float
    green: float
    blue: float

    def gains_to(self, other: _Rgb) -> str:
        pairs = (
            ("rr", self.red, other.red),
            ("gg", self.green, other.green),
            ("bb", self.blue, other.blue),
        )
        gains: list[str] = []
        for channel, reference, mean in pairs:
            gains.append(f"{channel}={_gain(reference, mean):.4f}")
        return ":".join(gains)


def _gain(reference: float, mean: float) -> float:
    if not mean:
        return 1.0
    low, high = clone_long_constants().colour_gain
    return min(max(reference / mean, low), high)


def _quoted(path: Path) -> str:
    return str(path.resolve()).replace("'", "'\\''")
