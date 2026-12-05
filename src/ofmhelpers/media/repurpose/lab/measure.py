# Copyright (C) 2026 jpkrajewski

import logging
import tempfile
import time
from pathlib import Path

import numpy as np
from pydantic import BaseModel, ConfigDict, Field

from ofmhelpers.config import settings
from ofmhelpers.media.ffmpeg import binary, run, run_bytes, run_log
from ofmhelpers.media.repurpose import Repurpose
from ofmhelpers.media.repurpose.checker import check
from ofmhelpers.media.repurpose.command import input_args
from ofmhelpers.media.repurpose.lab.constants import lab_constants
from ofmhelpers.media.repurpose.lab.schema import VmafLog
from ofmhelpers.media.repurpose.lab.space import Part, Strengths
from ofmhelpers.media.repurpose.transformations.video import (
    VideoSettings,
    VideoTransformer,
)
lazy from ofmhelpers.media.repurpose.probe import Source
lazy from ofmhelpers.media.repurpose.repurpose import EncodeStep, RunResult

logger = logging.getLogger(__name__)


class Throw(BaseModel):
    model_config = ConfigDict(frozen=True)
    trial: str
    part: Part
    strengths: Strengths


class Measurement(BaseModel):
    trial: str
    sample: str
    seed: int
    part: Part
    strengths: Strengths
    phase: str = ""
    video: dict[str, int] = Field(default_factory=dict)
    audio: int | None = None
    tmk_level2: float | None = None
    vmaf: float | None = None
    audio_change_db: float | None = None
    seconds: float = 0.0
    error: str | None = None

    @property
    def video_caught(self) -> int:
        return max(self.video.values(), default=0)


def measured(results: Path) -> list[Measurement]:
    rows: list[Measurement] = []
    for line in results.read_text(encoding="utf-8").splitlines():
        if line.strip():
            rows.append(Measurement.model_validate_json(line))
    return rows


def reference(
    step: EncodeStep,
    source: Source,
    sample: Path,
    dst: Path,
    work: Path,
) -> None:
    draws = step.video
    fps = step.encode.fps
    working_fps = step.encode.working_fps(source, draws.timeline.speed)
    ref = VideoTransformer.from_draws(
        VideoSettings(),
        draws.without_look(),
    )
    run(
        [
            binary("ffmpeg"),
            "-y",
            "-loglevel",
            "error",
            *input_args(sample, ref.timeline),
            *(["-r", fps] if fps else []),
            "-vf",
            ref.filters(work, working_fps=working_fps),
            "-an",
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-crf",
            "6",
            str(dst),
        ],
        lab_constants().measure_timeout_s,
    )


def vmaf(copy: Path, ref: Path, work: Path) -> float:
    graph = (
        f"[0:v]setpts=PTS-STARTPTS,fps={lab_constants().fps},format=yuv420p[d];"
        f"[1:v]setpts=PTS-STARTPTS,fps={lab_constants().fps},format=yuv420p[r];"
    )
    tool = settings.repurpose.lab_vmaf_ffmpeg
    if tool:
        log = work / "vmaf.json"
        graph += (
            f"[d][r]libvmaf=log_fmt=json:log_path={log}"
            ":n_threads=2:n_subsample=2:shortest=1"
        )
        run(
            [
                tool,
                "-v",
                "error",
                "-i",
                str(copy),
                "-i",
                str(ref),
                "-lavfi",
                graph,
                "-f",
                "null",
                "-",
            ],
            lab_constants().measure_timeout_s,
        )
        pooled = VmafLog.model_validate_json(log.read_text()).pooled_metrics
        return round(pooled.vmaf.mean, 2)
    graph += "[d][r]ssim=shortest=1"
    out = run_log(
        [
            binary("ffmpeg"),
            "-i",
            str(copy),
            "-i",
            str(ref),
            "-lavfi",
            graph,
            "-f",
            "null",
            "-",
        ],
        lab_constants().measure_timeout_s,
    )
    return round(float(out.rsplit("All:", 1)[1].split()[0]) * 100, 2)


def _pcm(path: Path, start: float = 0.0, seconds: float = 0.0) -> np.ndarray:
    argv = [binary("ffmpeg"), "-v", "error"]
    if start:
        argv += ["-ss", f"{start:.3f}"]
    if seconds:
        argv += ["-t", f"{seconds:.3f}"]
    argv += [
        "-i",
        str(path),
        "-vn",
        "-ac",
        "1",
        "-ar",
        str(lab_constants().rate),
        "-f",
        "f32le",
        "-",
    ]
    raw = run_bytes(argv, lab_constants().measure_timeout_s)
    return np.frombuffer(raw, dtype=np.float32)


def _bands(pcm: np.ndarray) -> np.ndarray:
    frames = (
        len(pcm) // lab_constants().hop - lab_constants().frame // lab_constants().hop
    )
    if frames <= 0:
        return np.zeros((0, lab_constants().bands))
    idx = (
        np.arange(lab_constants().frame)[None, :]
        + lab_constants().hop * np.arange(frames)[:, None]
    )
    spec = (
        np.abs(np.fft.rfft(pcm[idx] * np.hanning(lab_constants().frame), axis=1)) ** 2
    )
    freqs = np.fft.rfftfreq(lab_constants().frame, 1 / lab_constants().rate)
    edges = np.geomspace(80, 7600, lab_constants().bands + 1)
    band_energies: list[np.ndarray] = []
    for index in range(len(edges) - 1):
        in_band = (freqs >= edges[index]) & (freqs < edges[index + 1])
        band_energies.append(spec[:, in_band].sum(axis=1))
    out = np.stack(band_energies, axis=1)
    return 10 * np.log10(out + 1e-10)


def audio_change_db(copy: Path, sample: Path, start: float, seconds: float) -> float:
    source_bands = _bands(_pcm(sample, start, seconds))
    copy_bands = _bands(_pcm(copy))
    loud = source_bands.max() - 60
    best = float("inf")
    for lag in range(-lab_constants().max_lag, lab_constants().max_lag + 1):
        x, y = (
            (source_bands[lag:], copy_bands)
            if lag >= 0
            else (source_bands, copy_bands[-lag:])
        )
        n = min(len(x), len(y))
        if n < lab_constants().min_frames:
            continue
        mask = x[:n].max(axis=1) > loud
        if mask.sum() < lab_constants().min_loud:
            continue
        best = min(best, float(np.abs(x[:n][mask] - y[:n][mask]).mean()))
    return round(best, 2)


def _require_step(result: RunResult) -> EncodeStep:
    if result.step is None:
        msg = f"device {lab_constants().device} made no encode step"
        raise RuntimeError(msg)
    return result.step


def measure(
    throw: Throw,
    sample: Path,
    seed: int,
    *,
    full: bool = False,
    keep: Path | None = None,
) -> Measurement:
    started = time.monotonic()
    part = throw.part
    out = Measurement(
        trial=throw.trial,
        sample=sample.stem,
        seed=seed,
        part=part,
        strengths=throw.strengths,
    )
    try:
        with tempfile.TemporaryDirectory(prefix="lab_") as tmp:
            work = Path(tmp)
            copy = work / "copy.mp4"
            knobs = throw.strengths.preset()
            maker = Repurpose(
                sample,
                copy,
                seed=seed,
                timeout_s=lab_constants().measure_timeout_s,
            )
            maker.apply_device_preset(lab_constants().device)
            maker.video, maker.audio = knobs.video, knobs.audio
            result = maker.run()
            _require_step(result)
            report = check(sample, copy, timeout_s=lab_constants().measure_timeout_s)
            video_2 = {}
            for hashe in report.hashes:
                video_2[hashe.kind.value] = round(hashe.sequence.share * 100)
            video_3 = {}
            for descriptor in report.descriptors:
                video_3[descriptor.kind] = round(descriptor.sequence.share * 100)
            out.video = video_2 | video_3
            if report.tmk:
                weaker = min(report.tmk.level1, report.tmk.level2)
                out.video["tmk"] = min(100, round(weaker / report.tmk.threshold * 50))
                out.tmk_level2 = report.tmk.level2
            out.audio = (
                round(report.audio.matched_share * 100) if report.audio else None
            )
            step = _require_step(result)
            if full or part is Part.VIDEO:
                ref = work / "ref.mp4"
                reference(step, result.source, sample, ref, work)
                out.vmaf = vmaf(copy, ref, work)
            if (full or part is Part.AUDIO) and report.audio:
                timeline = step.video.timeline
                out.audio_change_db = audio_change_db(
                    copy,
                    sample,
                    timeline.start_s,
                    timeline.duration_s,
                )
            if keep:
                keep.parent.mkdir(parents=True, exist_ok=True)
                keep.write_bytes(copy.read_bytes())
    except Exception as exc:
        logger.warning(
            "lab: %s on %s not measured",
            throw.trial,
            sample.name,
            exc_info=True,
        )
        out.error = str(exc)[:500]
    out.seconds = round(time.monotonic() - started, 1)
    return out
