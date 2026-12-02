# Copyright (C) 2026 jpkrajewski

from decimal import Decimal
from typing import Any

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, ValidationError

from ofmhelpers.db.documents.jobs import GenerationRecord, TaskStatus
from ofmhelpers.db.jobs.schema import JobCost
from ofmhelpers.features.clone_pricing.errors import UnpricedError
from ofmhelpers.features.clone_pricing.pricing import clone_price
from ofmhelpers.features.clone_pricing.targets import clone_targets

_CENT_PARTS = Decimal("0.0001")


class _PricedRun(BaseModel):
    model_config = ConfigDict(extra="ignore")

    provider: str
    model: str
    resolution: str
    seconds: float = Field(
        gt=0,
        validation_alias=AliasChoices("seconds", "source_seconds", "duration"),
    )
    pieces: int = Field(default=0, ge=0)


def _usd(amount: float) -> Decimal:
    return Decimal(str(amount)).quantize(_CENT_PARTS)


def _priced_run(params: dict[str, Any]) -> _PricedRun | None:
    try:
        return _PricedRun.model_validate(params)
    except ValidationError:  # silent: not a priced clone run
        return None


def _clone_estimate(run: _PricedRun) -> float | None:
    target = clone_targets().get(run.provider)
    if target is None or target.model != run.model:
        return None
    try:
        price = clone_price(run.provider)
        if not price.billable:
            return None
        return price.per_second(run.resolution) * price.usd_per_credit * run.seconds
    except UnpricedError:  # silent: no price: unknown, never 0
        return None


def cost_of(params: dict[str, Any], generations: list[GenerationRecord]) -> JobCost:
    reported = []
    for generation in generations:
        if generation.cost_usd is not None:
            reported.append(generation.cost_usd)
    if reported:
        return JobCost(usd=_usd(sum(reported)))
    made = sum(1 for g in generations if g.state == TaskStatus.DONE)
    run = _priced_run(params) if made else None
    estimate = _clone_estimate(run) if run is not None else None
    if run is None or estimate is None:
        return JobCost()
    shares = run.pieces or len(generations)
    return JobCost(usd=_usd(estimate * made / shares), estimated=True)
