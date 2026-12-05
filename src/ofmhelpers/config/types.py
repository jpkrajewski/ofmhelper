# Copyright (C) 2026 jpkrajewski

import math
from enum import StrEnum
lazy import random

from pydantic import BaseModel, ConfigDict, Field

from ofmhelpers.config.constants import config_constants


class ImageLimits(BaseModel):
    model_config = ConfigDict(frozen=True)

    max_bytes: int = Field(gt=0)
    max_side: int = Field(gt=0)

    def with_max_bytes(self, max_bytes: int | None) -> ImageLimits:
        if not max_bytes:
            return self
        return ImageLimits(max_bytes=max_bytes, max_side=self.max_side)


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class GeoPoint(_Frozen):
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    altitude_m: float

    @property
    def iso6709(self) -> str:
        return f"{self.latitude:+08.4f}{self.longitude:+09.4f}{self.altitude_m:+08.3f}/"

    def moved(self, north_m: float, east_m: float) -> GeoPoint:
        lon_m = config_constants().m_per_degree * math.cos(math.radians(self.latitude))
        shifted_latitude = self.latitude + north_m / config_constants().m_per_degree
        shifted_longitude = self.longitude + east_m / lon_m
        return GeoPoint(
            latitude=max(-90.0, min(90.0, shifted_latitude)),
            longitude=(shifted_longitude + 180.0) % 360.0 - 180.0,
            altitude_m=self.altitude_m,
        )


class Place(_Frozen):
    center: GeoPoint
    jitter_m: float = Field(ge=0)
    accuracy_m: tuple[float, float]

    def sample(self, rng: random.Random) -> PlaceSample:
        distance = self.jitter_m * math.sqrt(rng.random())
        bearing = rng.uniform(0, 2 * math.pi)
        point = self.center.moved(
            distance * math.cos(bearing),
            distance * math.sin(bearing),
        )
        return PlaceSample(point=point, accuracy_m=rng.uniform(*self.accuracy_m))


class PlaceSample(_Frozen):
    point: GeoPoint
    accuracy_m: float


class StackedKey(_Frozen):
    name: str
    key: str


class AccountFolder(StrEnum):
    POSTED = "POSTED"
    TRIALS = "TRIALS"
    THREADS = "THREADS"
    SPOOFED = "SPOOFED"
