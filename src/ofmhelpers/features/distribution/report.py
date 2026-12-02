# Copyright (C) 2026 jpkrajewski

import datetime as dt

from pydantic import BaseModel, computed_field

from ofmhelpers.db.distribution import store
from ofmhelpers.db.self_links import store as self_links


class ModelDay(BaseModel):
    day: dt.date
    model: str
    pins: int = 0
    ig_pins: int = 0
    failed: int = 0
    link_views: int = 0
    link_clicks: int = 0


class ModelTotal(BaseModel):
    model: str
    days: int
    pins: int = 0
    ig_pins: int = 0
    failed: int = 0
    link_views: int = 0
    link_clicks: int = 0

    @computed_field  # type: ignore[prop-decorator]
    @property
    def views_per_linked_pin(self) -> float:
        linked = self.pins - self.ig_pins
        return round(self.link_views / linked, 2) if linked else 0.0


class AccountTotal(BaseModel):
    account: str
    days: int
    pins: int = 0
    failed: int = 0
    stopped: str | None = None


class Report(BaseModel):
    days: list[ModelDay]
    models: list[ModelTotal]
    accounts: list[AccountTotal]


def report(days: int, owner: int | None = None) -> Report:
    repo = store.repository()
    channels = repo.all_channels() if owner is None else repo.channels_of(owner)
    end = dt.datetime.now(dt.UTC).date()
    start = end - dt.timedelta(days=days - 1)
    by_day: dict[tuple[dt.date, str], ModelDay] = {}
    per_account = {}
    for channel in channels:
        per_account[channel.id] = AccountTotal(
            account=channel.account_name,
            days=days,
            stopped=channel.error,
        )
    for pins in repo.pins_by_day(list(per_account), start):
        row = by_day.setdefault(
            (pins.day, pins.preset),
            ModelDay(day=pins.day, model=pins.preset),
        )
        row.pins += pins.published
        row.ig_pins += pins.ig
        row.failed += pins.failed
        account = per_account[pins.channel_id]
        account.pins += pins.published
        account.failed += pins.failed
    owners = set()
    for each_c in channels:
        owners.add(each_c.user_id)
    links = {}
    for owner_item in owners:
        for each_m in repo.model_links(owner_item):
            links[each_m.link_id] = each_m.preset
    for link in self_links.days_of(list(links), start, end):
        model = links[link.link_id]
        for hit in link.days:
            row = by_day.setdefault(
                (hit.day, model),
                ModelDay(day=hit.day, model=model),
            )
            row.link_views += hit.views
            row.link_clicks += hit.clicks
    ordered = sorted(
        by_day.values(),
        key=lambda by_day_item: (by_day_item.day, by_day_item.model),
    )
    unique_models = set()
    for ordered_item in ordered:
        unique_models.add(ordered_item.model)
    models = sorted(unique_models)
    models_2 = []
    for each_m_2 in models:
        models_2.append(_model_total(each_m_2, ordered, days))
    return Report(
        days=ordered,
        models=models_2,
        accounts=list(per_account.values()),
    )


def _model_total(model: str, rows: list[ModelDay], days: int) -> ModelTotal:
    mine = []
    for row in rows:
        if row.model == model:
            mine.append(row)
    return ModelTotal(
        model=model,
        days=days,
        pins=sum(r.pins for r in mine),
        ig_pins=sum(r.ig_pins for r in mine),
        failed=sum(r.failed for r in mine),
        link_views=sum(r.link_views for r in mine),
        link_clicks=sum(r.link_clicks for r in mine),
    )
