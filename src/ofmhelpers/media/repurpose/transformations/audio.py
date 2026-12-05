# Copyright (C) 2026 jpkrajewski

lazy import random

from pydantic import BaseModel, ConfigDict, Field

from ofmhelpers.media.repurpose.transformations.constants import AudioConstants
from ofmhelpers.media.repurpose.values import Knobs, Value, chosen, draw, pick


class AudioSettings(Knobs):
    model_config = ConfigDict(frozen=True)
    constants: AudioConstants = Field(default=AudioConstants(), exclude=True)
    volume: Value | None = None
    pitch: Value | None = None
    phaser_shift: Value | None = None
    treble_db: Value | None = None
    bass_cut_db: Value | None = None
    highpass_hz: Value | None = None
    mid_db: Value | None = None
    echo: list[str] | str | None = None
    reverb_ms: Value | None = None
    reverb_decay: Value | None = None
    room_ms: Value | None = None
    loud: list[str] | str | None = None
    loudness: float = 1.0
    compress_db: Value | None = None
    deess_db: Value | None = None
    limit: Value | None = None
    room_tone: bool = False
    match_level: bool = False

    def merged(self, extra: AudioSettings | None) -> AudioSettings:
        if extra is None:
            return self
        return AudioSettings(
            constants=self.constants,
            volume=chosen(extra, "volume", self.volume, extra.volume),
            pitch=chosen(extra, "pitch", self.pitch, extra.pitch),
            phaser_shift=chosen(
                extra,
                "phaser_shift",
                self.phaser_shift,
                extra.phaser_shift,
            ),
            treble_db=chosen(extra, "treble_db", self.treble_db, extra.treble_db),
            bass_cut_db=chosen(
                extra,
                "bass_cut_db",
                self.bass_cut_db,
                extra.bass_cut_db,
            ),
            highpass_hz=chosen(
                extra,
                "highpass_hz",
                self.highpass_hz,
                extra.highpass_hz,
            ),
            mid_db=chosen(extra, "mid_db", self.mid_db, extra.mid_db),
            echo=chosen(extra, "echo", self.echo, extra.echo),
            reverb_ms=chosen(extra, "reverb_ms", self.reverb_ms, extra.reverb_ms),
            reverb_decay=chosen(
                extra,
                "reverb_decay",
                self.reverb_decay,
                extra.reverb_decay,
            ),
            room_ms=chosen(extra, "room_ms", self.room_ms, extra.room_ms),
            loud=chosen(extra, "loud", self.loud, extra.loud),
            loudness=chosen(extra, "loudness", self.loudness, extra.loudness),
            compress_db=chosen(
                extra,
                "compress_db",
                self.compress_db,
                extra.compress_db,
            ),
            deess_db=chosen(extra, "deess_db", self.deess_db, extra.deess_db),
            limit=chosen(extra, "limit", self.limit, extra.limit),
            room_tone=chosen(extra, "room_tone", self.room_tone, extra.room_tone),
            match_level=chosen(
                extra,
                "match_level",
                self.match_level,
                extra.match_level,
            ),
        )


class AudioDraws(BaseModel):
    model_config = ConfigDict(frozen=True)
    volume: float | None
    pitch: float | None
    phaser_ms: float | None
    treble_db: float | None
    bass_cut_db: float | None
    mid_db: float | None
    echo: str | None
    echo_ms: float | None
    echo_decay: float | None
    loud: str | None
    loud_value: float | None
    compress_db: float | None
    deess_db: float | None
    limit: float | None
    highpass_hz: float | None = None


def _draw(s: AudioSettings, rng: random.Random) -> AudioDraws:
    echo = pick(s.echo, rng) or (
        "reverb" if s.reverb_ms else "room" if s.room_ms else None
    )
    constants = s.constants
    loud = pick(s.loud, rng)
    span = constants.loud_range.get(loud) if loud else None
    phaser = draw(s.phaser_shift, rng)
    return AudioDraws(
        volume=draw(s.volume, rng),
        pitch=draw(s.pitch, rng),
        phaser_ms=(
            min(
                constants.phaser_delay_ms[1],
                max(
                    constants.phaser_delay_ms[0],
                    phaser * constants.phaser_delay_per_unit,
                ),
            )
            if phaser
            else None
        ),
        treble_db=draw(s.treble_db, rng),
        bass_cut_db=draw(s.bass_cut_db, rng),
        mid_db=draw(s.mid_db, rng),
        echo=echo,
        echo_ms=draw(s.reverb_ms if echo == "reverb" else s.room_ms, rng),
        echo_decay=draw(s.reverb_decay, rng),
        loud=loud if span else None,
        loud_value=rng.uniform(*span) if span else None,
        compress_db=draw(s.compress_db, rng),
        deess_db=draw(s.deess_db, rng),
        limit=draw(s.limit, rng),
        highpass_hz=draw(s.highpass_hz, rng),
    )


class AudioTransformer:
    def __init__(
        self,
        settings: AudioSettings,
        speed: float,
        sample_rate: int,
        rng: random.Random,
    ) -> None:
        self.settings = settings
        self.speed = speed
        self.sample_rate = sample_rate
        self.draws = _draw(settings, rng)

    def filters(self, makeup_db: float = 0.0) -> str:
        draws_item = self.draws
        chain = ["asetpts=PTS-STARTPTS", *self._pitch_and_tempo()]
        if draws_item.volume is not None and draws_item.volume != 1:
            chain.append(f"volume={draws_item.volume:.4f}")
        if draws_item.phaser_ms:
            chain.append(
                f"aphaser=delay={draws_item.phaser_ms:.3f}:decay=0.15:speed=0.3",
            )
        chain += self._tone()
        chain += self._echo()
        if draws_item.mid_db:
            chain.append(f"equalizer=f=1000:t=q:w=1:g={draws_item.mid_db:.2f}")
        chain += self._loud()
        if draws_item.compress_db is not None:
            chain.append(
                f"acompressor=threshold={draws_item.compress_db:.1f}dB:ratio=4:attack=5:release"
                "=50",
            )
        if draws_item.deess_db:
            chain.append(f"equalizer=f=7000:t=h:w=3000:g={-draws_item.deess_db:.2f}")
        if makeup_db > 0:
            chain.append(f"volume={makeup_db:.2f}dB")
        if draws_item.limit is not None:
            chain.append(
                f"alimiter=limit={draws_item.limit:.3f}:attack=5:release=50:level=false",
            )
        return ",".join(chain)

    def _tone(self) -> list[str]:
        draws = self.draws
        chain: list[str] = []
        if draws.treble_db:
            chain.append(f"equalizer=f=8000:t=h:w=2000:g={draws.treble_db:.2f}")
        if draws.bass_cut_db:
            chain.append(f"equalizer=f=150:t=h:w=100:g={-draws.bass_cut_db:.2f}")
        if draws.highpass_hz:
            chain.append(f"highpass=f={draws.highpass_hz:.0f}")
        return chain

    def _pitch_and_tempo(self) -> list[str]:
        chain = []
        tempo = self.speed
        pitch = self.draws.pitch
        if pitch is not None and abs(pitch) >= self.settings.constants.pitch_min:
            rate = round(self.sample_rate * 2 ** (pitch / 12))
            chain += [
                f"aresample={self.sample_rate}",
                f"asetrate={rate}",
                f"aresample={self.sample_rate}",
            ]
            tempo = self.speed * self.sample_rate / rate
        return [*chain, f"atempo={tempo:.6g}"]

    def _echo(self) -> list[str]:
        draws_item = self.draws
        if not draws_item.echo_ms:
            return []
        if draws_item.echo == "reverb":
            return [
                (
                    f"aecho=0.8:0.88:{draws_item.echo_ms:.0f}:"
                    f"{draws_item.echo_decay or 0.4:.2f}"
                ),
            ]
        tap = draws_item.echo_ms * self.settings.constants.room_echo_second_tap
        return [f"aecho=0.8:0.9:{draws_item.echo_ms:.0f}|{tap:.0f}:0.3|0.2"]

    def _loud(self) -> list[str]:
        draws_item = self.draws
        if draws_item.loud is None or draws_item.loud_value is None:
            return []
        loud_value, loudness = draws_item.loud_value, self.settings.loudness
        effect = {
            "chorus": (
                f"chorus=0.5:0.85:{loud_value:.0f}|{loud_value + 5:.0f}"
                f":{0.2 * loudness:.3f}|{0.15 * loudness:.3f}:0.25|0.3:1|0.75"
            ),
            "flanger": (
                f"flanger=delay={loud_value:.1f}"
                f":depth={min(min(loud_value, 10) * loudness, 10):.2f}"
                ":width=25:speed=0.5"
            ),
            "phaser": (
                f"aphaser=in_gain=0.4:out_gain=0.74:delay={loud_value:.1f}"
                f":decay={0.2 * loudness:.3f}:speed=0.5"
            ),
            "tremolo": f"tremolo=f={loud_value:.1f}:d={0.15 * loudness:.3f}",
            "vibrato": f"vibrato=f={loud_value:.1f}:d={0.12 * loudness:.3f}",
        }
        return [effect[draws_item.loud]]


def room_tone_input(seconds: float, sample_rate: int) -> list[str]:
    source = f"anoisesrc=color=pink:amplitude=0.002:sample_rate={sample_rate}"
    return ["-f", "lavfi", "-t", f"{seconds:.3f}", "-i", source]
