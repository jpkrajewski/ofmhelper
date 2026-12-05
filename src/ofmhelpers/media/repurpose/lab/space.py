# Copyright (C) 2026 jpkrajewski

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, RootModel

from ofmhelpers.media.repurpose.presets import Preset
from ofmhelpers.media.repurpose.transformations.patterns import Pattern


class Part(StrEnum):
    VIDEO = "video"
    AUDIO = "audio"


class Role(StrEnum):
    FRAMING = "framing"
    LOOK = "look"


class Shape(StrEnum):
    SYM = "sym"
    AROUND_ONE = "around_one"
    UP = "up"
    POS = "pos"
    DOWN = "down"
    NEG = "neg"
    AROUND = "around"


class KnobExtra(BaseModel):
    model_config = ConfigDict(frozen=True)
    look: list[str] = Field(default_factory=list)
    pattern: list[str] = Field(default_factory=list)
    echo: list[str] = Field(default_factory=list)
    reverb_ms: list[float] = Field(default_factory=list)
    loud: list[str] = Field(default_factory=list)


class Knob(BaseModel):
    model_config = ConfigDict(frozen=True)
    name: str
    field: str
    part: Part
    role: Role
    shape: Shape
    cap: float
    base: float = 0.0
    integer: bool = False
    extra: KnobExtra = Field(default_factory=KnobExtra)

    def value(self, strength: float) -> list[float]:
        strength_item = strength
        lo, hi = {
            Shape.SYM: (-strength_item, strength_item),
            Shape.AROUND_ONE: (1 - strength_item, 1 + strength_item),
            Shape.UP: (1 + strength_item / 2, 1 + strength_item),
            Shape.POS: (strength_item / 2, strength_item),
            Shape.DOWN: (1 - strength_item, 1 - strength_item / 2),
            Shape.NEG: (-strength_item, -strength_item / 2),
            Shape.AROUND: (self.base - strength_item, self.base + strength_item),
        }[self.shape]
        if self.integer:
            lo, hi = max(1, round(lo)), max(1, round(hi))
        return [round(lo, 5), round(hi, 5)]


def _v(name: str, role: Role, shape: Shape, cap: float) -> Knob:
    return Knob(
        name=name,
        field=name,
        part=Part.VIDEO,
        role=role,
        shape=shape,
        cap=cap,
    )


def _a(
    name: str,
    shape: Shape,
    cap: float,
    *,
    field: str = "",
    extra: KnobExtra | None = None,
) -> Knob:
    return Knob(
        name=name,
        field=field or name,
        part=Part.AUDIO,
        role=Role.LOOK,
        shape=shape,
        cap=cap,
        extra=extra or KnobExtra(),
    )


def _loud_knobs() -> list[Knob]:
    loud: list[Knob] = []
    for effect in ("chorus", "flanger", "phaser", "tremolo", "vibrato"):
        loud.append(
            _a(
                f"loud_{effect}",
                Shape.POS,
                1.0,
                field="loudness",
                extra=KnobExtra(loud=[effect]),
            ),
        )
    return loud


F, L = Role.FRAMING, Role.LOOK
_PATTERNS = [p.value for p in Pattern]

KNOBS: list[Knob] = [
    _v("speed", F, Shape.AROUND_ONE, 0.06),
    _v("trim_head_s", F, Shape.POS, 0.5),
    _v("cut_head", F, Shape.POS, 0.07),
    _v("cut_tail", F, Shape.POS, 0.07),
    _v("zoom", F, Shape.UP, 0.06),
    _v("shift_y", F, Shape.SYM, 0.03),
    _v("corner_zoom", F, Shape.UP, 0.06),
    _v("stretch", F, Shape.UP, 0.03),
    _v("tilt", F, Shape.SYM, 1.0),
    _v("perspective", F, Shape.POS, 0.03),
    _v("shake", F, Shape.POS, 0.006),
    _v("drift", F, Shape.POS, 0.045),
    _v("size", F, Shape.DOWN, 0.05),
    _v("saturation", L, Shape.AROUND_ONE, 0.15),
    _v("contrast", L, Shape.AROUND_ONE, 0.1),
    _v("brightness", L, Shape.SYM, 0.05),
    _v("gamma", L, Shape.AROUND_ONE, 0.04),
    Knob(
        name="colortemp",
        field="colortemp",
        part=Part.VIDEO,
        role=L,
        shape=Shape.AROUND,
        cap=700.0,
        base=6500.0,
    ),
    _v("tone_mid", L, Shape.SYM, 10.0),
    _v("tone_shoulder", L, Shape.SYM, 6.0),
    _v("tint", L, Shape.SYM, 0.06),
    _v("sharpen", L, Shape.POS, 1.2),
    _v("vignette", L, Shape.POS, 0.4),
    Knob(
        name="chroma_px",
        field="chroma_px",
        part=Part.VIDEO,
        role=L,
        shape=Shape.POS,
        cap=2.0,
        integer=True,
    ),
    _v("noise", L, Shape.POS, 10.0),
    _v("exposure", L, Shape.SYM, 0.15),
    Knob(
        name="border",
        field="border",
        part=Part.VIDEO,
        role=L,
        shape=Shape.POS,
        cap=0.03,
        extra=KnobExtra(look=["border"]),
    ),
    Knob(
        name="pattern",
        field="pattern_opacity",
        part=Part.VIDEO,
        role=L,
        shape=Shape.POS,
        cap=0.06,
        extra=KnobExtra(look=["pattern"], pattern=_PATTERNS),
    ),
    _v("sharpen_late", L, Shape.POS, 0.4),
    _v("particles", L, Shape.POS, 12.0),
    _a("volume", Shape.AROUND_ONE, 0.06),
    _a("pitch", Shape.SYM, 0.5),
    _a("phaser_shift", Shape.POS, 10.0),
    _a("treble_db", Shape.POS, 4.0),
    _a("bass_cut_db", Shape.POS, 3.0),
    _a("mid_db", Shape.SYM, 3.0),
    _a(
        "reverb",
        Shape.POS,
        0.45,
        field="reverb_decay",
        extra=KnobExtra(echo=["reverb"], reverb_ms=[40.0, 90.0]),
    ),
    _a("room", Shape.POS, 50.0, field="room_ms", extra=KnobExtra(echo=["room"])),
    *_loud_knobs(),
    _a("compress_db", Shape.NEG, 24.0),
    _a("deess_db", Shape.POS, 3.0),
    _a("limit", Shape.DOWN, 0.12),
]
BY_NAME = {k.name: k for k in KNOBS}


class _Settings(BaseModel, extra="allow"):
    pass


def knobs(part: Part) -> list[Knob]:
    items: list[Knob] = []
    for knob in KNOBS:
        if knob.part is part:
            items.append(knob)
    return items


class Strengths(RootModel[dict[str, float]]):
    model_config = ConfigDict(frozen=True)

    def over_cap(self) -> bool:
        for name, strength in self.root.items():
            if strength > BY_NAME[name].cap + 1e-9:
                return True
        return False

    def described(self) -> str:
        knob_values: list[str] = []
        for name, strength in sorted(self.root.items()):
            knob_values.append(f"{name}={strength:g}")
        return " ".join(knob_values)

    def settings(self, part: Part) -> _Settings:
        values: dict[str, Any] = {"match_level": True} if part is Part.AUDIO else {}
        for name, strength in self.root.items():
            knob = BY_NAME[name]
            if knob.part is not part or strength <= 0:
                continue
            if knob.field == "loudness":
                values[knob.field] = max(
                    values.get("loudness", 0.0),
                    round(strength, 3),
                )
            else:
                values[knob.field] = knob.value(strength)
            for key, extra in knob.extra:
                if extra:
                    values[key] = sorted({*values.get(key, []), *extra})
        return _Settings.model_validate(values)

    def preset(self, label: str = "") -> Preset:
        return Preset.model_validate(
            {
                "label": label,
                "video": self.settings(Part.VIDEO).model_dump(),
                "audio": self.settings(Part.AUDIO).model_dump(),
            },
        )
