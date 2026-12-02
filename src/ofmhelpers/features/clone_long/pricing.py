# Copyright (C) 2026 jpkrajewski

from pydantic import BaseModel, ConfigDict

from ofmhelpers.features.clone_pricing.errors import UnpricedError
from ofmhelpers.features.clone_pricing.pricing import clone_price


class Quote(BaseModel):
    model_config = ConfigDict(frozen=True)

    seconds: float
    pieces: int
    credits: float
    usd: float

    @property
    def label(self) -> str:
        noun = "piece" if self.pieces == 1 else "pieces"
        return f"{self.seconds:.0f} s · {self.pieces} {noun} · ${self.usd:.2f}"


class Rate(BaseModel):
    model_config = ConfigDict(frozen=True)

    credits_per_s: dict[str, float]
    usd_per_credit: float
    billable: bool = True

    def quote(self, seconds: float, resolution: str, pieces: int) -> Quote:
        total = seconds * self._per_second(resolution)
        return Quote(
            seconds=round(seconds, 1),
            pieces=pieces,
            credits=round(total, 1),
            usd=round(total * self.usd_per_credit, 2),
        )

    def _per_second(self, resolution: str) -> float:
        if not self.billable:
            return 0.0
        if resolution not in self.credits_per_s:
            msg = f"No clone price at {resolution}"
            raise UnpricedError(msg)
        return self.credits_per_s[resolution]


def rate(provider: str) -> Rate:
    price = clone_price(provider)
    return Rate(
        credits_per_s=price.credits_per_video_s,
        usd_per_credit=price.usd_per_credit,
        billable=price.billable,
    )
