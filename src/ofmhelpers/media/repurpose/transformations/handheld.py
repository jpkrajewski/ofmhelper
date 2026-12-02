# Copyright (C) 2026 jpkrajewski

import math
lazy import random

from pydantic import BaseModel, ConfigDict

from ofmhelpers.media.repurpose.values import Value
lazy from ofmhelpers.media.repurpose.transformations.constants import HandheldConstants

Range = tuple[float, float]


class Wave(BaseModel):
    model_config = ConfigDict(frozen=True)
    amp: float
    freq: float
    phase: float

    def expr(self) -> str:
        return f"{self.amp:.6f}*sin(2*PI*{self.freq:.5f}*t+{self.phase:.4f})"


def _wave(rng: random.Random, amp: float, freq: Range) -> Wave:
    return Wave(amp=amp, freq=rng.uniform(*freq), phase=rng.uniform(0.0, 2 * math.pi))


def _uniform(rng: random.Random, bounds: Value | None) -> float:
    if bounds is None:
        return rng.uniform(0.0, 0.0)
    if isinstance(bounds, tuple):
        return rng.uniform(*bounds)
    return rng.uniform(bounds, bounds)


def _motion(
    rng: random.Random,
    shake: float,
    drift: float,
    seconds: float,
    c: HandheldConstants,
) -> list[Wave]:
    waves = []
    for lo, hi, share in c.shake_bands:
        waves.append(_wave(rng, shake * share * rng.uniform(0.8, 1.2), (lo, hi)))
    cycles = (c.drift_cycles[0] / seconds, c.drift_cycles[1] / seconds)
    waves.append(_wave(rng, drift, cycles))
    items: list[Wave] = []
    for wave in waves:
        if wave.amp > 0:
            items.append(wave)
    return items


class HandheldMotion(BaseModel):
    model_config = ConfigDict(frozen=True)
    tilt: Value | None = None
    perspective: Value | None = None
    shake: Value | None = None
    drift: Value | None = None


class Handheld(BaseModel):
    model_config = ConfigDict(frozen=True)
    tilt_deg: float = 0.0
    corners: tuple[float, float, float, float] = (0.0, 0.0, 0.0, 0.0)
    x: tuple[Wave, ...] = ()
    y: tuple[Wave, ...] = ()
    aspect: float = 1.0

    @classmethod
    def sample(
        cls,
        rng: random.Random,
        *,
        motion: HandheldMotion,
        seconds: float,
        aspect: float,
        constants: HandheldConstants,
    ) -> Handheld:
        skew = _uniform(rng, motion.perspective)
        top, bottom, left, right = (rng.uniform(-skew, skew) for _ in range(4))
        shake_amp = _uniform(rng, motion.shake)
        drift_amp = _uniform(rng, motion.drift)
        seconds = max(seconds, constants.min_seconds)
        return cls(
            tilt_deg=round(_uniform(rng, motion.tilt), 3),
            corners=(top, bottom, left, right),
            x=tuple(_motion(rng, shake_amp, drift_amp, seconds, constants)),
            y=tuple(
                _motion(
                    rng,
                    shake_amp * rng.uniform(0.6, 0.9),
                    drift_amp * rng.uniform(0.5, 1.0),
                    seconds,
                    constants,
                ),
            ),
            aspect=aspect,
        )

    def warped(self, c: HandheldConstants) -> bool:
        return max(abs(self.tilt_deg), *map(abs, self.corners)) > c.warp_eps

    @property
    def reach(self) -> float:
        return max(sum(w.amp for w in self.x), sum(w.amp for w in self.y))

    def overscan(self, c: HandheldConstants) -> float:
        radians = math.radians(abs(self.tilt_deg))
        cover = math.cos(radians) + self.aspect * math.sin(radians)
        skew = 1 + 2 * max(map(abs, self.corners))
        return cover * skew + 2 * self.reach + c.overscan_spare

    def filters(self, c: HandheldConstants) -> list[str]:
        warped = self.warped(c)
        if not warped and not self.reach:
            return []
        overscan_item = self.overscan(c)
        chain = [
            f"scale=w=trunc(iw*{overscan_item:.5f}/2)*2:h=trunc(ih*{overscan_item:.5f}/2)*2",
        ]
        if warped:
            chain.append(self._perspective())
        chain.append(
            f"crop=w=trunc(iw/{overscan_item:.5f}/2)*2:h=trunc(ih/{overscan_item:.5f}/2)*2"
            f":x={_window(self.x, 'iw', 'ow')}:y={_window(self.y, 'ih', 'oh')}",
        )
        return chain

    def _perspective(self) -> str:
        radians = math.radians(self.tilt_deg)
        cosine, sine = math.cos(radians), math.sin(radians)
        top, bottom, left, right = self.corners
        quad = (
            (top, left),
            (1 - top, right),
            (bottom, 1 - left),
            (1 - bottom, 1 - right),
        )
        coords = []
        for i, (fx, fy) in enumerate(quad):
            dx, dy = fx - 0.5, fy - 0.5
            x_expression = f"{0.5 + dx * cosine:.6f}*W{-dy * sine:+.6f}*H"
            y_expression = f"{dx * sine:.6f}*W{0.5 + dy * cosine:+.6f}*H"
            coords.append(f"x{i}={x_expression}:y{i}={y_expression}")
        return f"perspective={':'.join(coords)}:sense=destination:interpolation=linear"


def _window(waves: tuple[Wave, ...], inner: str, outer: str) -> str:
    motion = "+".join(w.expr() for w in waves) or "0"
    free = f"({inner}-{outer})"
    return f"max(0\\,min({free}\\,{free}/2+min(ow\\,oh)*({motion})))"
