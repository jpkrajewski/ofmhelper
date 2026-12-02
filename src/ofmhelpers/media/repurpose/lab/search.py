# Copyright (C) 2026 jpkrajewski

import argparse
import hashlib
import random
import time
from abc import ABC, abstractmethod
from concurrent.futures import FIRST_COMPLETED, Future, ProcessPoolExecutor, wait
from pathlib import Path
from statistics import mean
from typing import TYPE_CHECKING, Any, override

import optuna
from pydantic import BaseModel

from ofmhelpers.media.repurpose.lab.calibrate import Calibration, cross_pairs
from ofmhelpers.media.repurpose.lab.constants import lab_constants
from ofmhelpers.media.repurpose.lab.measure import (
    Measurement,
    Throw,
    measure,
    measured,
)
from ofmhelpers.media.repurpose.lab.space import Part, Strengths, knobs

if TYPE_CHECKING:
    from collections.abc import Iterator


class Job(BaseModel):
    throw: Throw
    phase: str
    sample: Path
    seed: int
    study_trial: int | None = None


def _seed(trial: str, clip: str) -> int:
    return int(hashlib.sha256(f"{trial}|{clip}".encode()).hexdigest()[:8], 16)


def _jobs(
    throw: Throw,
    phase: str,
    clips: list[Path],
    study_trial: int | None = None,
) -> list[Job]:
    planned: list[Job] = []
    for clip in clips:
        planned.append(
            Job(
                throw=throw,
                phase=phase,
                sample=clip,
                seed=_seed(throw.trial, clip.name),
                study_trial=study_trial,
            ),
        )
    return planned


def ablation(clips: list[Path]) -> Iterator[Job]:
    pair = clips[:2]
    for part in Part:
        baseline = Throw(trial=f"base_{part.value}", part=part, strengths=Strengths({}))
        yield from _jobs(baseline, "baseline", pair)
    for part in Part:
        for knob in knobs(part):
            for step in (1 / 3, 2 / 3, 1.0, lab_constants().over_cap):
                s = round(knob.cap * step, 5)
                alone = Throw(
                    trial=f"abl_{knob.name}_{step:.2f}",
                    part=part,
                    strengths=Strengths({knob.name: s}),
                )
                yield from _jobs(alone, "ablation", pair)


def throws(clips: list[Path], rng: random.Random) -> Iterator[Job]:
    n = 0
    while True:
        n += 1
        part = Part.AUDIO if n % 3 == 0 else Part.VIDEO
        picked: dict[str, float] = {}
        for knob in knobs(part):
            if rng.random() < lab_constants().random_on:
                picked[knob.name] = round(
                    knob.cap * rng.uniform(0.2, lab_constants().over_cap),
                    5,
                )
        thrown = Throw(trial=f"rnd_{n}", part=part, strengths=Strengths(picked))
        yield from _jobs(thrown, "random", rng.sample(clips, 2))


class MeasurementSink(ABC):
    @abstractmethod
    def done(self, job: Job, result: Measurement) -> None: ...


class Searcher(MeasurementSink):
    def __init__(self, clips: list[Path], seed: int, baseline: float) -> None:
        self.clips = clips
        self.baseline = baseline
        self.rng = random.Random(seed)
        self.studies = {
            Part.VIDEO: optuna.create_study(
                directions=["minimize", "maximize"],
                sampler=optuna.samplers.NSGAIISampler(seed=seed),
            ),
            Part.AUDIO: optuna.create_study(
                directions=["minimize", "minimize"],
                sampler=optuna.samplers.NSGAIISampler(seed=seed + 1),
            ),
        }
        self.open: dict[
            tuple[Part, int],
            tuple[optuna.Trial, list[Measurement], int],
        ] = {}

    def jobs(self) -> Iterator[Job]:
        n = 0
        while True:
            n += 1
            part = Part.AUDIO if n % 3 == 0 else Part.VIDEO
            trial = self.studies[part].ask()
            strengths = {}
            for k in knobs(part):
                suggest_categorical = trial.suggest_categorical(
                    f"{k.name}_on",
                    [False, True],
                )
                suggest_float = trial.suggest_float(k.name, 0.15 * k.cap, k.cap)
                if suggest_categorical:
                    strengths[k.name] = round(suggest_float, 5)
            picked = self.rng.sample(self.clips, min(3, len(self.clips)))
            self.open[(part, trial.number)] = (trial, [], len(picked))
            asked = Throw(
                trial=f"opt_{part.value}_{trial.number}",
                part=part,
                strengths=Strengths(strengths),
            )
            yield from _jobs(asked, "search", picked, trial.number)

    @override
    def done(self, job: Job, result: Measurement) -> None:
        part = job.throw.part
        key = (part, job.study_trial or 0)
        if job.study_trial is None or key not in self.open:
            return
        trial, got, want = self.open[key]
        got.append(result)
        if len(got) < want:
            return
        del self.open[key]
        study = self.studies[part]
        if any(m.error for m in got):
            study.tell(trial, state=optuna.trial.TrialState.FAIL)
            return
        if part is Part.VIDEO:
            vmaf = mean(m.vmaf or 0 for m in got)
            trial.set_constraint(
                "vmaf_floor",
                self.baseline - lab_constants().vmaf_drop - vmaf,
            )
            study.tell(trial, [mean(_found(m) for m in got), min(vmaf, self.baseline)])
        else:
            study.tell(
                trial,
                [
                    mean(m.audio or 0 for m in got),
                    mean(m.audio_change_db or 0 for m in got),
                ],
            )

    def _ranked(self, results: Path) -> list[_Ranked]:
        trials: dict[str, list[Measurement]] = {}
        for row in measured(results):
            if row.phase == "random" and not row.error:
                trials.setdefault(row.trial, []).append(row)
        ranked: list[_Ranked] = []
        for found in trials.values():
            first = found[0]
            if first.strengths.over_cap():
                continue
            score = self._score(first.part, found)
            if score is not None:
                ranked.append(
                    _Ranked(score=score, part=first.part, strengths=first.strengths),
                )
        return ranked

    def _score(self, part: Part, found: list[Measurement]) -> float | None:
        vmafs: list[float] = []
        caught: list[float] = []
        heard: list[float] = []
        for row in found:
            vmafs.append(row.vmaf or 0)
            caught.append(mean(row.video.values() or [0]))
            heard.append(row.audio or 0)
        if part is Part.AUDIO:
            return mean(heard)
        if mean(vmafs) < self.baseline - lab_constants().vmaf_drop:
            return None
        return mean(caught)

    def seed(self, results: Path) -> int:
        ranked = sorted(self._ranked(results), key=lambda found: found.score)
        count = 0
        for part in Part:
            taken = 0
            for found in ranked:
                if found.part is not part or taken >= lab_constants().seeds[part.value]:
                    continue
                params: dict[str, Any] = {}
                for knob in knobs(part):
                    params[f"{knob.name}_on"] = knob.name in found.strengths.root
                    params[knob.name] = min(
                        max(
                            found.strengths.root.get(knob.name, 0.5 * knob.cap),
                            0.15 * knob.cap,
                        ),
                        knob.cap,
                    )
                self.studies[part].enqueue_trial(params)
                taken += 1
                count += 1
        return count


class _Ranked(BaseModel):
    score: float
    part: Part
    strengths: Strengths


def _found(m: Measurement) -> float:
    return mean(m.video.values()) if m.video else 100.0


def baseline_vmaf(results: Path) -> float:
    if not results.exists():
        return lab_constants().default_baseline
    got: list[float] = []
    for row in measured(results):
        if row.trial == "base_video" and row.vmaf:
            got.append(row.vmaf)
    return round(mean(got), 2) if got else lab_constants().default_baseline


class Runner:
    def __init__(self, workers: int, results: Path, sink: MeasurementSink) -> None:
        self.pool = ProcessPoolExecutor(workers)
        self.room = workers + 4
        self.results = results
        self.sink = sink
        self.inflight: dict[Future[Measurement], Job] = {}
        self.count = 0
        self.started = time.monotonic()

    def submit(self, job: Job) -> None:
        future = self.pool.submit(measure, job.throw, job.sample, job.seed)
        self.inflight[future] = job

    def collect(self, *, block: bool) -> None:
        if not self.inflight:
            return
        finished, _ = wait(
            self.inflight,
            timeout=None if block else 0,
            return_when=FIRST_COMPLETED,
        )
        with self.results.open("a", encoding="utf-8") as out:
            for future in finished:
                job = self.inflight.pop(future)
                result = future.result()
                result.phase = job.phase
                out.write(result.model_dump_json() + "\n")
                self.count += 1
                self.sink.done(job, result)
                self._progress(job)

    def _progress(self, job: Job) -> None:
        if self.count % 25 == 0:
            print(
                f"{time.monotonic() - self.started:6.0f}s  "
                f"{self.count} measured  ({job.phase})",
                flush=True,
            )

    def phase(self, jobs: Iterator[Job], until: float) -> None:
        for job in jobs:
            while len(self.inflight) >= self.room:
                self.collect(block=True)
            if time.monotonic() >= until:
                return
            self.submit(job)

    def finish(self) -> None:
        while self.inflight:
            self.collect(block=True)
        self.pool.shutdown()


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Repurpose knob search")
    parser.add_argument("clips", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--minutes", type=float, default=30)
    parser.add_argument("--workers", type=int, default=16)
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument(
        "--calibrate-only",
        action="store_true",
        help="only the cross-pair check",
    )
    parser.add_argument(
        "--phases",
        default="ablation,random,search",
        help="comma list, in order",
    )
    args = parser.parse_args(argv)
    clips = sorted(args.clips.glob("*.mp4"))
    args.out.mkdir(parents=True, exist_ok=True)
    optuna.logging.set_verbosity(optuna.logging.WARNING)
    saved = args.out / "calibration.json"
    checked = (
        Calibration.model_validate_json(saved.read_text(encoding="utf-8"))
        if saved.exists()
        else cross_pairs(clips, args.out)
    )
    print(
        f"cross pairs: {len(checked.pairs)}, SSCD flagged {checked.sscd_flagged}, "
        f"TMK flagged {checked.tmk_flagged}",
        flush=True,
    )
    if args.calibrate_only:
        return
    started = time.monotonic()
    budget = args.minutes * 60
    results = args.out / "results.jsonl"
    baseline = baseline_vmaf(results)
    searcher = Searcher(clips, args.seed, baseline)
    runner = Runner(args.workers, results, searcher)
    wanted = args.phases.split(",")
    if "random" not in wanted and results.exists():
        print(f"seeded {searcher.seed(results)} trials", flush=True)
    print(
        f"VMAF baseline {baseline}, floor {baseline - lab_constants().vmaf_drop}",
        flush=True,
    )

    phases = {
        "ablation": ablation(clips),
        "random": throws(clips, random.Random(args.seed)),
        "search": searcher.jobs(),
    }
    for name, jobs in phases.items():
        if name not in wanted:
            continue
        print(f"phase {name}", flush=True)
        runner.phase(jobs, started + budget * lab_constants().phase_ends[name])
    runner.finish()
    print(
        f"done: {runner.count} measurements in {time.monotonic() - started:.0f}s",
        flush=True,
    )


if __name__ == "__main__":
    main()
