# Copyright (C) 2026 jpkrajewski

lazy import random

from pydantic import BaseModel, ConfigDict, Field

from ofmhelpers.media.repurpose.transformations.constants import AdjustConstants
from ofmhelpers.media.repurpose.values import Knobs, Value, draw


class AdjustSettings(Knobs):
    model_config = ConfigDict(frozen=True)
    constants: AdjustConstants = Field(default=AdjustConstants(), exclude=True)
    temp: Value | None = None
    tint: Value | None = None
    saturation: Value | None = None
    lightness: Value | None = None
    exposure: Value | None = None
    contrast: Value | None = None
    highlight: Value | None = None
    shadow: Value | None = None
    whites: Value | None = None
    blacks: Value | None = None
    brilliance: Value | None = None
    sharpen: Value | None = None
    clarity: Value | None = None
    particles: Value | None = None
    fade: Value | None = None
    vignette: Value | None = None


class AdjustDraws(BaseModel):
    model_config = ConfigDict(frozen=True)
    temp: float | None
    tint: float | None
    saturation: float | None
    lightness: float | None
    exposure: float | None
    contrast: float | None
    highlight: float | None
    shadow: float | None
    whites: float | None
    blacks: float | None
    brilliance: float | None
    sharpen: float | None
    clarity: float | None
    particles: float | None
    fade: float | None
    vignette: float | None

    @classmethod
    def sample(cls, s: AdjustSettings, rng: random.Random) -> AdjustDraws:
        mapping = {}
        for name, value in s:
            if name in cls.model_fields:
                mapping[name] = draw(value, rng)
        return cls(
            **mapping,
        )

    def colour(self, c: AdjustConstants) -> list[str]:
        chain = []
        if self.temp:
            kelvin = c.neutral_k - self.temp * c.temp_k_per_unit
            chain.append(f"colortemperature=temperature={kelvin:.0f}")
        if self.tint:
            g = -self.tint * c.tint_per_unit
            chain.append(f"colorbalance=gs={g:.4f}:gm={g:.4f}:gh={g:.4f}")
        eq = self._eq(c)
        if eq:
            chain.append(eq)
        curve = self._curve(c)
        if curve:
            chain.append(curve)
        return chain

    def _eq(self, c: AdjustConstants) -> str | None:
        contrast = self.contrast or 0.0
        saturation = (1 + (self.saturation or 0.0) * c.saturation_per_unit) * (
            1 + contrast * c.contrast_saturation_per_unit
        )
        gamma = 1 + contrast * c.contrast_gamma_per_unit
        brightness = (self.lightness or 0.0) * c.lightness_per_unit
        if (saturation, gamma, brightness) == (1, 1, 0):
            return None
        return (
            f"eq=saturation={saturation:.4f}:gamma={gamma:.4f}"
            f":brightness={brightness:.4f}"
        )

    def _curve(self, c: AdjustConstants) -> str | None:
        knobs = (
            self.highlight,
            self.shadow,
            self.whites,
            self.blacks,
            self.brilliance,
            self.fade,
        )
        if not any(knobs):
            return None
        curve_per_unit = c.curve_per_unit
        brilliance, fade = self.brilliance or 0.0, self.fade or 0.0
        blacks, whites = self.blacks or 0.0, self.whites or 0.0
        black_y = max(0.0, blacks * curve_per_unit) + fade * c.fade_black_per_unit
        black_x = max(0.0, -blacks * curve_per_unit)
        shadow_y = (
            0.25
            + (self.shadow or 0.0) * curve_per_unit
            + brilliance * c.brilliance_shadow_per_unit
        )
        highlight_y = (
            0.75
            + (self.highlight or 0.0) * curve_per_unit
            - brilliance * c.brilliance_highlight_per_unit
        )
        white_y = 1 + min(0.0, whites * curve_per_unit) - fade * c.fade_white_per_unit
        white_x = 1 - max(0.0, whites * curve_per_unit)
        points = [
            (black_x, black_y),
            (0.25, shadow_y),
            (0.5, 0.5),
            (0.75, highlight_y),
            (white_x, white_y),
        ]
        rising: list[tuple[float, float]] = []
        for x, y in points:
            low = rising[-1][1] + c.min_step if rising else 0.0
            rising.append((x, min(1.0, max(low, y))))
        return "curves=all='" + " ".join(f"{x:.4f}/{y:.4f}" for x, y in rising) + "'"

    def exposure_filters(self, c: AdjustConstants) -> list[str]:
        if not self.exposure:
            return []
        return [f"exposure=exposure={self.exposure * c.exposure_stops_per_unit:.4f}"]

    def vignette_filters(self, c: AdjustConstants) -> list[str]:
        if not self.vignette:
            return []
        angle = abs(self.vignette) * c.vignette_angle_per_unit
        mode = ":mode=backward" if self.vignette < 0 else ""
        return [f"vignette=a={angle:.4f}{mode}"]

    def output_filters(self, seed: int, c: AdjustConstants) -> list[str]:
        chain = []
        if self.sharpen:
            chain.append(f"unsharp=5:5:{self.sharpen * c.sharpen_per_unit:.4f}")
        if self.clarity:
            size = c.clarity_size
            chain.append(
                f"unsharp={size}:{size}:{self.clarity * c.clarity_per_unit:.4f}",
            )
        if self.particles:
            grain = self.particles * c.particles_grain_per_unit
            chain.append(
                f"format=yuv420p,noise=alls={grain:.2f}:allf=t:all_seed={seed}",
            )
        return chain
