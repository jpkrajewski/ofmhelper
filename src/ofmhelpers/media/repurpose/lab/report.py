# Copyright (C) 2026 jpkrajewski

import argparse
import csv
import html
import json
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from statistics import mean
from typing import Any
lazy from collections.abc import Sequence

from pydantic import BaseModel, ConfigDict

from ofmhelpers.media.ffmpeg import binary, run
from ofmhelpers.media.repurpose.lab.constants import lab_constants
from ofmhelpers.media.repurpose.lab.measure import (
    Measurement,
    Throw,
    measure,
    measured,
)
from ofmhelpers.media.repurpose.lab.space import Part, Strengths


class TrialRow(BaseModel):
    trial: str
    phase: str
    part: Part
    strengths: Strengths
    clips: int
    errors: int
    caught: float
    methods: dict[str, float]
    audio: float | None
    vmaf: float | None
    change_db: float | None
    over_cap: bool


class _Pick(BaseModel):
    name: str
    trial: TrialRow


class _LabPreset(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    strengths: Strengths


class _FlatRow(BaseModel, extra="allow"):
    pass


def _load(results: Path) -> list[TrialRow]:
    rows: dict[str, list[Measurement]] = defaultdict(list)
    for row in measured(results):
        rows[row.trial].append(row)
    trials: list[TrialRow] = []
    for name, trial_rows in rows.items():
        trials.append(_trial(name, trial_rows))
    return trials


def _named(picks: list[_Pick], name: str) -> TrialRow | None:
    return next((p.trial for p in picks if p.name == name), None)


def _avg(values: Sequence[float | None]) -> float | None:
    got = []
    for value in values:
        if value is not None:
            got.append(value)
    return round(mean(got), 2) if got else None


def _trial(name: str, rows: list[Measurement]) -> TrialRow:
    first = rows[0]
    measured_ok: list[Measurement] = []
    for row in rows:
        if not row.error:
            measured_ok.append(row)
    caught: list[float | None] = []
    audio: list[float | None] = []
    vmaf: list[float | None] = []
    change_db: list[float | None] = []
    for row in measured_ok:
        caught.append(row.video_caught)
        audio.append(row.audio)
        vmaf.append(row.vmaf)
        change_db.append(row.audio_change_db)
    methods: dict[str, float] = {}
    for method in lab_constants().methods:
        shares: list[float | None] = []
        for row in measured_ok:
            shares.append(row.video.get(method))
        average = _avg(shares)
        if average is not None:
            methods[method] = average
    return TrialRow(
        trial=name,
        phase=first.phase,
        part=first.part,
        strengths=first.strengths,
        clips=len(rows),
        errors=len(rows) - len(measured_ok),
        caught=_avg(caught) or 0.0,
        methods=methods,
        audio=_avg(audio),
        vmaf=_avg(vmaf),
        change_db=_avg(change_db),
        over_cap=first.strengths.over_cap(),
    )


def _pick_video(trials: list[TrialRow], base_vmaf: float) -> list[_Pick]:
    pool = []
    for trial in trials:
        if (
            trial.part is Part.VIDEO
            and not trial.errors
            and trial.vmaf
            and trial.phase != "baseline"
        ):
            pool.append(trial)
    picks: list[_Pick] = []
    for name, drop in lab_constants().video_picks.items():
        floor = base_vmaf - drop
        fit = []
        for pool_item in pool:
            if (
                pool_item.vmaf
                and pool_item.vmaf >= floor
                and (name == "wild" or not pool_item.over_cap)
            ):
                fit.append(pool_item)
        if fit:
            best = min(
                fit,
                key=lambda fit_item: (
                    mean(fit_item.methods.values()) if fit_item.methods else 100.0,
                    fit_item.caught,
                    -(fit_item.vmaf or 0),
                ),
            )
            picks.append(_Pick(name=name, trial=best))
    return picks


def _pick_audio(trials: list[TrialRow], base_db: float) -> list[_Pick]:
    pool = []
    for trial in trials:
        if (
            trial.part is Part.AUDIO
            and not trial.errors
            and trial.change_db is not None
            and trial.phase != "baseline"
        ):
            pool.append(trial)
    picks: list[_Pick] = []
    for name, extra in lab_constants().audio_picks.items():
        fit = []
        for pool_item in pool:
            if (pool_item.change_db or 0) <= base_db + extra and (
                name == "wild" or not pool_item.over_cap
            ):
                fit.append(pool_item)
        if fit:
            best = min(
                fit,
                key=lambda fit_item: (fit_item.audio or 0, fit_item.change_db or 0),
            )
            picks.append(_Pick(name=name, trial=best))
    return picks


def _write_csv(path: Path, rows: Sequence[_FlatRow]) -> None:
    if not rows:
        return
    dumped: list[dict[str, Any]] = []
    for row in rows:
        dumped.append(row.model_dump())
    with path.open("w", newline="", encoding="utf-8") as out:
        writer = csv.DictWriter(out, fieldnames=list(dumped[0]))
        writer.writeheader()
        writer.writerows(dumped)


def _flat(trial: TrialRow, pick: str = "") -> _FlatRow:
    row: dict[str, Any] = {"pick": pick} if pick else {}
    row["trial"] = trial.trial
    row["phase"] = trial.phase
    row["part"] = trial.part.value
    row["caught_%"] = trial.caught
    row["methods_beaten"] = sum(
        1
        for method in lab_constants().methods
        if method in trial.methods
        and trial.methods[method] < lab_constants().caught_percent
    )
    row["mean_found_%"] = (
        round(mean(trial.methods.values()), 1) if trial.methods else None
    )
    for method, share in trial.methods.items():
        row[f"{method}_%"] = share
    row["audio_%"] = trial.audio
    row["vmaf"] = trial.vmaf
    row["change_db"] = trial.change_db
    row["over_cap"] = trial.over_cap
    row["knobs"] = trial.strengths.described()
    return _FlatRow.model_validate(row)


def _flats(trials: list[TrialRow]) -> list[_FlatRow]:
    rows: list[_FlatRow] = []
    for trial in trials:
        rows.append(_flat(trial))
    return rows


def _validation_row(checked: Measurement) -> _FlatRow:
    row: dict[str, Any] = {
        "preset": checked.trial.removeprefix("val_"),
        "clip": checked.sample,
        "seed": checked.seed,
        "caught_%": checked.video_caught,
    }
    for method, share in checked.video.items():
        row[f"{method}_%"] = share
    row["audio_%"] = checked.audio
    row["vmaf"] = checked.vmaf
    row["change_db"] = checked.audio_change_db
    row["error"] = checked.error
    return _FlatRow.model_validate(row)


class _Validation(BaseModel):
    throw: Throw
    clip: Path
    seed: int
    keep: Path | None = None


def _validate(job: _Validation) -> Measurement:
    return measure(job.throw, job.clip, job.seed, full=True, keep=job.keep)


def _presets(video: list[_Pick], audio: list[_Pick]) -> list[_LabPreset]:
    presets: list[_LabPreset] = []
    for name in lab_constants().video_picks:
        knobs: dict[str, float] = {}
        for picked in (_named(video, name), _named(audio, name)):
            if picked:
                knobs |= picked.strengths.root
        presets.append(_LabPreset(name=name, strengths=Strengths(knobs)))
    return presets


def _write_presets(
    report: Path,
    presets: list[_LabPreset],
    video: list[_Pick],
    audio: list[_Pick],
) -> None:
    for preset in presets:
        name, strengths = preset.name, preset.strengths
        video_pick, audio_pick = _named(video, name), _named(audio, name)
        video_trial = video_pick.trial if video_pick else "-"
        audio_trial = audio_pick.trial if audio_pick else "-"
        made = strengths.preset(
            label=f"stealth {name}: lab pick (video {video_trial}, "
            f"audio {audio_trial})",
        )
        body = made.model_dump(mode="json", exclude_unset=True)
        body["device"] = "strip"
        (report / "presets" / f"stealth_{name}.json").write_text(
            json.dumps(body, indent=2),
            encoding="utf-8",
        )


def _validation_jobs(
    presets: list[_LabPreset],
    clips: list[Path],
    report: Path,
) -> list[_Validation]:
    jobs: list[_Validation] = []
    for preset in presets:
        name = preset.name
        throw = Throw(trial=f"val_{name}", part=Part.VIDEO, strengths=preset.strengths)
        for index, clip in enumerate(clips):
            for seed in lab_constants().validation_seeds:
                example = (
                    seed == lab_constants().validation_seeds[0]
                    and index < lab_constants().example_clips
                )
                keep = report / "examples" / f"_copy_{name}_{clip.stem}.mp4"
                jobs.append(
                    _Validation(
                        throw=throw,
                        clip=clip,
                        seed=seed,
                        keep=keep if example else None,
                    ),
                )
    return jobs


def _pick_rows(video: list[_Pick], audio: list[_Pick]) -> list[_FlatRow]:
    rows: list[_FlatRow] = []
    for part, picks in (("video", video), ("audio", audio)):
        for picked in picks:
            rows.append(_flat(picked.trial, pick=f"{part} {picked.name}"))
    return rows


def _best_explored(explored: list[TrialRow]) -> list[_FlatRow]:
    best: list[_FlatRow] = []
    for part, shown in ((Part.VIDEO, 40), (Part.AUDIO, 20)):
        of_part: list[TrialRow] = []
        for trial in explored:
            if trial.part is part:
                of_part.append(trial)
        best += _flats(of_part[:shown])
    return best


def _side_by_side(source: Path, copy: Path, dst: Path) -> None:
    run(
        [
            binary("ffmpeg"),
            "-y",
            "-v",
            "error",
            "-i",
            str(source),
            "-i",
            str(copy),
            "-filter_complex",
            (
                "[0:v]setpts=PTS-STARTPTS,scale=-2:960[s];"
                "[1:v]setpts=PTS-STARTPTS,scale=-2:960[c];"
                "[s][c]hstack=shortest=1,format=yuv420p"
            ),
            "-map",
            "1:a?",
            "-c:v",
            "libx264",
            "-crf",
            "24",
            "-preset",
            "fast",
            "-c:a",
            "aac",
            "-shortest",
            str(dst),
        ],
        900,
    )


def _table(rows: Sequence[_FlatRow]) -> str:
    if not rows:
        return "<p>none</p>"
    head = "".join(f"<th>{html.escape(column)}</th>" for column in rows[0].model_dump())
    body = "".join(
        "<tr>"
        + "".join(
            f"<td>{html.escape('' if cell is None else str(cell))}</td>"
            for cell in row.model_dump().values()
        )
        + "</tr>"
        for row in rows
    )
    return f"<table><tr>{head}</tr>{body}</table>"


def _summary_row(name: str, validated: list[Measurement]) -> _FlatRow:
    measured = []
    for validated_item in validated:
        if validated_item.trial == f"val_{name}" and not validated_item.error:
            measured.append(validated_item)
    video_caughts = []
    audios = []
    vmafs = []
    audio_change_dbs = []
    for each_m in measured:
        video_caughts.append(each_m.video_caught)
        audios.append(each_m.audio)
        vmafs.append(each_m.vmaf)
        audio_change_dbs.append(each_m.audio_change_db)
    return _FlatRow.model_validate(
        {
            "preset": f"stealth_{name}",
            "copies": len(measured),
            "picture caught (copies)": sum(
                m.video_caught >= lab_constants().caught_percent for m in measured
            ),
            "sound caught (copies)": sum(
                (m.audio or 0) >= lab_constants().caught_percent for m in measured
            ),
            "picture found % (mean)": _avg(video_caughts),
            "sound found % (mean)": _avg(audios),
            "VMAF (mean)": _avg(vmafs),
            "VMAF (min)": min(
                (m.vmaf for m in measured if m.vmaf is not None),
                default=None,
            ),
            "sound change dB (mean)": _avg(audio_change_dbs),
        },
    )


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Lab report")
    parser.add_argument("clips", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--workers", type=int, default=16)
    args = parser.parse_args(argv)
    clips = sorted(args.clips.glob("*.mp4"))
    report = args.out / "report"
    (report / "presets").mkdir(parents=True, exist_ok=True)
    (report / "examples").mkdir(parents=True, exist_ok=True)
    trials = _load(args.out / "results.jsonl")
    base_db = next((t.change_db for t in trials if t.trial == "base_audio"), 0.0) or 0.0

    ablation = sorted(
        (t for t in trials if t.phase in ("baseline", "ablation")),
        key=lambda t: (t.part.value, t.trial),
    )
    _write_csv(report / "knobs.csv", _flats(ablation))
    explored = sorted(
        (t for t in trials if t.phase in ("random", "search")),
        key=lambda t: (
            t.part.value,
            t.caught if t.part is Part.VIDEO else (t.audio or 0),
        ),
    )
    _write_csv(report / "trials.csv", _flats(explored))

    base_vmaf = next((t.vmaf for t in trials if t.trial == "base_video"), None) or 95.0
    video, audio = _pick_video(trials, base_vmaf), _pick_audio(trials, base_db)
    presets = _presets(video, audio)
    _write_presets(report, presets, video, audio)
    with ProcessPoolExecutor(args.workers) as pool:
        validated = list(pool.map(_validate, _validation_jobs(presets, clips, report)))
    validation_rows: list[_FlatRow] = []
    for checked in validated:
        validation_rows.append(_validation_row(checked))
    _write_csv(report / "validation.csv", validation_rows)
    summary: list[_FlatRow] = []
    for preset in presets:
        summary.append(_summary_row(preset.name, validated))
    examples = []
    for preset in presets:
        name = preset.name
        for clip in clips[: lab_constants().example_clips]:
            copy = report / "examples" / f"_copy_{name}_{clip.stem}.mp4"
            if copy.exists():
                dst = report / "examples" / f"{name}_{clip.stem}.mp4"
                _side_by_side(clip, copy, dst)
                copy.unlink()
                examples.append((name, clip.stem, dst.name))

    knob_rows = _flats(ablation)
    pick_rows = _pick_rows(video, audio)
    videos = "".join(
        f"<figure><video controls preload='metadata' "
        f"src='examples/{html.escape(f)}'></video>"
        f"<figcaption>stealth_{html.escape(n)} · {html.escape(c)} "
        f"(left source, right copy)</figcaption></figure>"
        for n, c, f in examples
    )
    page = f"""<!doctype html><meta charset=utf-8><title>Repurpose lab</title>
<style>body{{font:14px system-ui;margin:24px;max-width:1400px}}table{{border-collapse:collapse;margin:8px 0 24px;font-size:12px}}
td,th{{border:1px solid #ccc;padding:3px 6px;text-align:left}}th{{background:#f3f3f3}}figure{{display:inline-block;margin:0 12px 12px 0}}
video{{height:480px}}</style>
<h1>Repurpose lab</h1>
<p>% = share of the copy a method finds in the source (50+ = caught). VMAF: picture damage vs a reference with the same framing (100 = identical; an untouched copy scores {base_vmaf}: the 720p encode alone; sharpening can push VMAF above it). Sound change: dB from the source (untouched copy: {base_db} dB).</p>
<h2>Presets (validated on {len(clips)} clips x {len(lab_constants().validation_seeds)} seeds)</h2>{_table(summary)}
<p>Files: presets/stealth_*.json</p>
<h2>Examples</h2>{videos}
<h2>Picks</h2>{_table(pick_rows)}
<h2>Each knob alone</h2>{_table(knob_rows)}
<h2>Best 60 explored (random throws + search)</h2>{_table(_best_explored(explored))}
"""
    (report / "index.html").write_text(page, encoding="utf-8")
    print(f"report: {report / 'index.html'}", flush=True)


if __name__ == "__main__":
    main()
