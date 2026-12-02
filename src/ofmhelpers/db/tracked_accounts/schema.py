# Copyright (C) 2026 jpkrajewski

import math
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from enum import StrEnum
from typing import Annotated, Any, Self
from urllib.parse import urlencode

from pydantic import (
    AfterValidator,
    AliasChoices,
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    computed_field,
    model_validator,
)

from ofmhelpers.db.documents.tracked_accounts import AccountMetrics, AccountProfile
from ofmhelpers.db.tracked_accounts.constants import tracked_accounts_constants


class PostViews(BaseModel):
    views: int
    posted_at: float


class PostStat(PostViews):
    id: str = Field(validation_alias=AliasChoices("post_id", "id"))
    url: str
    thumbnail_url: str = ""


class ViewWindow(BaseModel):
    days: int
    views: int
    posts: int
    covered: bool = True

    @classmethod
    def of(
        cls,
        posts: Sequence[PostViews],
        days: int,
        as_of: float,
        covered_since: float | None,
    ) -> Self:
        since = as_of - days * 86400
        recent = []
        for post in posts:
            if post.posted_at >= since:
                recent.append(post)
        return cls(
            days=days,
            views=sum(p.views for p in recent),
            posts=len(recent),
            covered=covered_since is not None and covered_since <= since,
        )


class AccountStats(BaseModel):
    profile: AccountProfile
    posts: list[PostStat] = Field(default_factory=list)
    hidden_posts: int = 0
    complete: bool = True
    since: float | None = None
    limited: bool = False
    source: str = ""
    scanned_at: float

    @computed_field  # type: ignore[prop-decorator]
    @property
    def views_scanned(self) -> int:
        return sum(p.views for p in self.posts)

    @property
    def reach(self) -> float:
        if self.complete:
            return 0.0
        if self.since is not None:
            return self.since
        return min((p.posted_at for p in self.posts), default=self.scanned_at)

    def metrics(self) -> AccountMetrics:
        return AccountMetrics(
            followers=self.profile.followers,
            following=self.profile.following,
            posts_scanned=len(self.posts),
            views_scanned=self.views_scanned,
            hidden_posts=self.hidden_posts,
            limited=self.limited,
            source=self.source,
        )


def _creator_name(value: str) -> str:
    name = " ".join(value.split())[:64]
    if name.startswith("("):
        msg = "A creator name cannot start with '('"
        raise ValueError(msg)
    return name


CreatorName = Annotated[str, AfterValidator(_creator_name)]


def ago(ts: float, now: float | None = None) -> str:
    seconds = max((now or time.time()) - ts, 0)
    for unit, size in (("d", 86400), ("h", 3600), ("min", 60)):
        if seconds >= size:
            return f"{int(seconds // size)} {unit} ago"
    return "just now"


def pct_change(now: int, before: int) -> float | None:
    return (now - before) / before * 100 if before else None


class Period(BaseModel):
    days: int

    @property
    def label(self) -> str:
        return "Last 24 hours" if self.days == 1 else f"Last {self.days} days"

    @property
    def short(self) -> str:
        return "24h" if self.days == 1 else f"{self.days}d"


class AccountStatus(StrEnum):
    SCANNING = "scanning"
    ACTIVE = "active"
    PRIVATE = "private"
    ERROR = "error"


class Baseline(BaseModel):
    days: int
    followers: int
    taken_at: float


class Growth(BaseModel):
    delta: int
    pct: float | None
    since: float
    full: bool


class ViewsChange(BaseModel):
    views: int
    previous: int | None

    @property
    def pct(self) -> float | None:
        return None if self.previous is None else pct_change(self.views, self.previous)


class TopPosts(BaseModel):
    posts: list[PostStat]
    in_period: bool

    @property
    def max_views(self) -> int:
        return max((p.views for p in self.posts), default=0)


class TrackedAccount(BaseModel):
    id: int
    user_id: int
    platform: str
    handle: str
    profile_url: str
    platform_label: str
    creator: str | None = None
    notes: str = ""
    added_at: float
    scanned_at: float | None = None
    claimed_at: float | None = None
    syncing: bool = False
    untracked_at: float | None = None
    error: str | None = None
    profile: AccountProfile | None = None
    metrics: AccountMetrics | None = None
    baselines: list[Baseline] = Field(default_factory=list)
    first: Baseline | None = None
    last_scan_at: float | None
    post_views: list[PostViews] = Field(default_factory=list)
    covered_since: float | None = None
    posts: list[PostStat] = Field(default_factory=list)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def status(self) -> AccountStatus:
        if self.error:
            return AccountStatus.ERROR
        if self.profile is None:
            return AccountStatus.SCANNING
        if self.profile.is_private:
            return AccountStatus.PRIVATE
        return AccountStatus.ACTIVE

    @property
    def name(self) -> str:
        return (self.profile.display_name if self.profile else "") or self.handle

    @property
    def followers_hidden(self) -> bool:
        return bool(self.profile and self.profile.followers_hidden)

    @property
    def hidden_posts(self) -> int:
        return self.metrics.hidden_posts if self.metrics else 0

    @property
    def followers(self) -> int | None:
        if self.metrics is None or self.followers_hidden:
            return None
        return self.metrics.followers

    def growth(self, days: int) -> Growth | None:
        if self.metrics is None or self.followers_hidden:
            return None
        now = self.metrics.followers
        base = next((b for b in self.baselines if b.days == days), None)
        if base is not None:
            full = True
        elif (
            self.first and self.last_scan_at and self.first.taken_at < self.last_scan_at
        ):
            base, full = self.first, False
        else:
            return None
        return Growth(
            delta=now - base.followers,
            pct=pct_change(now, base.followers),
            since=base.taken_at,
            full=full,
        )

    def window(self, days: int) -> ViewWindow | None:
        if self.metrics is None or self.last_scan_at is None:
            return None
        found = ViewWindow.of(
            self.post_views,
            days,
            self.last_scan_at,
            self.covered_since,
        )
        return found if found.covered else None

    def views(self, days: int) -> ViewsChange | None:
        if (last := self.window(days)) is None:
            return None
        both = self.window(2 * days)
        return ViewsChange(
            views=last.views,
            previous=both.views - last.views if both else None,
        )

    def posts_in(self, days: int) -> int | None:
        return found.posts if (found := self.window(days)) else None

    def top_posts(self, days: int, limit: int) -> TopPosts:
        since = (self.scanned_at or time.time()) - days * 86400
        recent = []
        for post in self.posts:
            if post.posted_at >= since:
                recent.append(post)
        if recent:
            ranked = sorted(
                recent,
                key=lambda recent_item: recent_item.views,
                reverse=True,
            )
            return TopPosts(posts=ranked, in_period=True)
        ranked = sorted(
            self.posts,
            key=lambda post_item: post_item.views,
            reverse=True,
        )[:limit]
        return TopPosts(posts=ranked, in_period=False)


class SortOrder(StrEnum):
    DESC = "desc"
    ASC = "asc"


class AccountSort(StrEnum):
    FOLLOWERS = "followers"
    NEWEST = "newest"
    GROWTH = "growth"
    VIEWS = "views"
    HANDLE = "handle"


class AccountQuery(BaseModel):
    q: str = Field(default="", max_length=64)
    platform: str = Field(default="instagram", max_length=32)
    creator: str = Field(default="", max_length=64)
    status: AccountStatus | None = None
    sort: AccountSort = AccountSort.FOLLOWERS
    order: SortOrder | None = None
    period: int | None = Field(default=None, ge=1, le=3650)
    page: int = Field(default=1, ge=1)
    per_page: int | None = Field(default=None, ge=1, le=1000)

    @model_validator(mode="before")
    @classmethod
    def _blank_is_unset(cls, data: JsonValue) -> JsonValue:
        if isinstance(data, Mapping):
            mapping = {}
            for k, v in data.items():
                if v != "":
                    mapping[k] = v
            return mapping
        return data

    def matches(self, a: TrackedAccount) -> bool:
        needle = self.q.strip().lstrip("@").lower()
        haystack = f"{a.handle} {a.name} {a.notes} {a.creator or ''}".lower()
        if self.creator == tracked_accounts_constants().no_creator:
            creator_ok = a.creator is None
        else:
            creator_ok = not self.creator or a.creator == self.creator
        return (
            (not needle or needle in haystack)
            and (not self.platform or a.platform == self.platform)
            and creator_ok
            and (self.status is None or a.status == self.status)
        )

    @property
    def direction(self) -> SortOrder:
        if self.order is not None:
            return self.order
        return SortOrder.ASC if self.sort == AccountSort.HANDLE else SortOrder.DESC

    def sort_link(self, sort: AccountSort) -> str:
        if sort != self.sort:
            return self.link(changes={"sort": sort, "order": None})
        flipped = SortOrder.ASC if self.direction == SortOrder.DESC else SortOrder.DESC
        return self.link(changes={"order": flipped})

    def ordered(
        self,
        accounts: list[TrackedAccount],
        days: int,
    ) -> list[TrackedAccount]:

        def views(a: TrackedAccount) -> int | None:
            change = a.views(days)
            return change.views if change else None

        def growth(a: TrackedAccount) -> int | None:
            change = a.growth(days)
            return change.delta if change else None

        keys: dict[AccountSort, Callable[[TrackedAccount], Any]] = {
            AccountSort.FOLLOWERS: lambda a: a.followers,
            AccountSort.GROWTH: growth,
            AccountSort.VIEWS: views,
            AccountSort.HANDLE: lambda a: a.handle,
        }
        reverse = self.direction == SortOrder.DESC
        if self.sort == AccountSort.NEWEST:
            return accounts if reverse else accounts[::-1]
        key = keys[self.sort]
        known = []
        for account in accounts:
            if key(account) is not None:
                known.append(account)
        unknown = []
        for each_a in accounts:
            if key(each_a) is None:
                unknown.append(each_a)
        return sorted(known, key=key, reverse=reverse) + unknown

    def link(
        self,
        path: str = "/accounts",
        changes: dict[str, object] | None = None,
    ) -> str:
        data = self.model_dump(mode="json")
        data["page"] = 1
        data.update(changes or {})
        defaults = AccountQuery().model_dump(mode="json")
        params = {}
        for k, v in data.items():
            if v not in (None, "") and v != defaults[k]:
                params[k] = v
        return path + (f"?{urlencode(params)}" if params else "")


class AccountSummary(BaseModel):
    accounts: int
    followers: int
    followers_hidden: int
    views: int | None
    hidden_posts: int
    unreachable: int
    limited: int

    @classmethod
    def of(cls, accounts: list[TrackedAccount], days: int) -> Self:
        changes = [c for a in accounts if (c := a.views(days)) is not None]
        bad = (AccountStatus.ERROR, AccountStatus.PRIVATE)
        return cls(
            accounts=len(accounts),
            followers=sum(a.followers or 0 for a in accounts),
            followers_hidden=sum(a.followers_hidden for a in accounts),
            views=sum(c.views for c in changes) if changes else None,
            hidden_posts=sum(a.hidden_posts for a in accounts),
            unreachable=sum(a.status in bad for a in accounts),
            limited=sum(bool(a.metrics and a.metrics.limited) for a in accounts),
        )


class AccountPage(BaseModel):
    rows: list[TrackedAccount]
    total: int
    page: int
    pages: int
    per_page: int

    @property
    def first(self) -> int:
        return (self.page - 1) * self.per_page + 1 if self.total else 0

    @property
    def last(self) -> int:
        return self.first + len(self.rows) - 1 if self.rows else 0

    @classmethod
    def of(cls, accounts: list[TrackedAccount], page: int, per_page: int) -> Self:
        pages = max((len(accounts) + per_page - 1) // per_page, 1)
        page = min(page, pages)
        start = (page - 1) * per_page
        return cls(
            rows=accounts[start : start + per_page],
            total=len(accounts),
            page=page,
            pages=pages,
            per_page=per_page,
        )


class Creator(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: int
    name: str


class Snapshot(BaseModel):
    taken_at: float
    followers: int
    metrics: AccountMetrics


class DailyRow(BaseModel):
    day: str
    snapshot: Snapshot
    delta: int | None


def _nice_step(raw: float) -> int:
    if raw <= 1:
        return 1
    magnitude = 10 ** math.floor(math.log10(raw))
    return int(next(m * magnitude for m in (1, 2, 5, 10) if m * magnitude >= raw))


def tick_label(value: int, step: int, top: int) -> str:
    if value == 0:
        return "0"
    for unit, suffix, floor in ((1_000_000, "M", 1_000_000), (1_000, "k", 10_000)):
        if top >= floor:
            decimals = 0 if step >= unit else min(3, math.ceil(math.log10(unit / step)))
            return f"{value / unit:,.{decimals}f}{suffix}"
    return f"{value:,}"


class ChartPoint(BaseModel):
    taken_at: float
    followers: int
    change: int | None
    x: float
    y: float


class YTick(BaseModel):
    label: str
    y: float


class XTick(BaseModel):
    taken_at: float
    x: float


def _runs(
    points: list[ChartPoint],
    slot: list[float],
    gap_s: float,
) -> list[list[ChartPoint]]:
    runs: list[list[ChartPoint]] = [[points[0]]]
    for index in range(1, len(points)):
        if slot[index] - slot[index - 1] > gap_s:
            runs.append([points[index]])
        else:
            runs[-1].append(points[index])
    return runs


def _gaps(points: list[ChartPoint], slot: list[float], gap_s: float) -> list[str]:
    gaps: list[str] = []
    for index in range(1, len(points)):
        if slot[index] - slot[index - 1] > gap_s:
            earlier = points[index - 1]
            point = points[index]
            gaps.append(
                f"M{earlier.x:.2f} {earlier.y:.2f}L{point.x:.2f} {point.y:.2f}",
            )
    return gaps


def _lines(runs: list[list[ChartPoint]]) -> list[str]:
    lines = []
    for run in runs:
        if len(run) > 1:
            lines.append("M" + "L".join(f"{p.x:.2f} {p.y:.2f}" for p in run))
    return lines


def _dots(points: list[ChartPoint], runs: list[list[ChartPoint]]) -> list[ChartPoint]:
    dotted = {0, len(points) - 1}
    for run in runs:
        if len(run) == 1:
            dotted.add(points.index(run[0]))
    found = []
    for index in sorted(dotted):
        found.append(points[index])
    return found


class FollowerChart(BaseModel):
    daily: bool
    points: list[ChartPoint] = Field(default_factory=list)
    lines: list[str] = Field(default_factory=list)
    gaps: list[str] = Field(default_factory=list)
    dots: list[ChartPoint] = Field(default_factory=list)
    y_ticks: list[YTick] = Field(default_factory=list)
    x_ticks: list[XTick] = Field(default_factory=list)

    @property
    def ready(self) -> bool:
        return len(self.points) >= 2  # noqa: PLR2004

    @property
    def start(self) -> ChartPoint:
        return self.points[0]

    @property
    def end(self) -> ChartPoint:
        return self.points[-1]

    @property
    def span_days(self) -> int:
        return _day(self.end.taken_at) - _day(self.start.taken_at)

    @property
    def delta(self) -> int:
        return self.end.followers - self.start.followers

    @property
    def pct(self) -> float | None:
        return pct_change(self.end.followers, self.start.followers)

    @classmethod
    def of(cls, snaps: list[Snapshot], *, daily: bool, gap_s: float) -> Self:
        if len(snaps) < 2:  # noqa: PLR2004
            points_2 = []
            for snap in snaps:
                points_2.append(_point(snap, change=None, x=0, y=0))
            return cls(
                daily=daily,
                points=points_2,
            )
        values = []
        for each_s in snaps:
            values.append(each_s.followers)
        axis = _y_domain(min(values), max(values))
        low, high, step = axis.low, axis.high, axis.step
        slot = []
        for each_s_2 in snaps:
            slot.append(
                _day(each_s_2.taken_at) * tracked_accounts_constants().day_s
                if daily
                else each_s_2.taken_at,
            )
        slot_item = slot[0]
        span_t = (slot[-1] - slot_item) or 1

        def x(t: float) -> float:
            return (t - slot_item) / span_t * 100

        def y(v: float) -> float:
            return (high - v) / (high - low) * 100

        points = []
        for prev, each_s_3, each_t in zip([None, *snaps], snaps, slot, strict=False):
            points.append(
                _point(
                    each_s_3,
                    each_s_3.followers - prev.followers if prev else None,
                    x(each_t),
                    y(each_s_3.followers),
                ),
            )
        runs = _runs(points, slot, gap_s)
        gaps = _gaps(points, slot, gap_s)
        lines_2 = _lines(runs)
        dots_2 = _dots(points, runs)
        y_ticks_2 = []
        for each_v in range(-(-low // step) * step, high + 1, step):
            y_ticks_2.append(YTick(label=tick_label(each_v, step, high), y=y(each_v)))
        return cls(
            daily=daily,
            points=points,
            lines=lines_2,
            gaps=gaps,
            dots=dots_2,
            y_ticks=y_ticks_2,
            x_ticks=_x_ticks(slot_item, span_t, daily=daily),
        )


def _x_ticks(start: float, span_t: float, *, daily: bool) -> list[XTick]:
    if daily:
        return _day_ticks(start, span_t)
    x_ticks: list[XTick] = []
    for fraction in (0, 0.5, 1):
        x_ticks.append(XTick(taken_at=start + span_t * fraction, x=fraction * 100))
    return x_ticks


def _point(snap: Snapshot, change: int | None, x: float, y: float) -> ChartPoint:
    return ChartPoint(
        taken_at=snap.taken_at,
        followers=snap.followers,
        change=change,
        x=x,
        y=y,
    )


def _day(t: float) -> int:
    return int(t // tracked_accounts_constants().day_s)


def _day_ticks(t0: float, span_t: float) -> list[XTick]:
    days = max(1, round(span_t / tracked_accounts_constants().day_s))
    every = -(-(days + 1) // tracked_accounts_constants().chart_max_x_labels)
    x_ticks_2: list[XTick] = []
    for index in range(days % every, days + 1, every):
        x_ticks_2.append(
            XTick(
                taken_at=t0 + index * tracked_accounts_constants().day_s,
                x=index / days * 100,
            ),
        )
    return x_ticks_2


def _steps() -> Iterator[int]:
    yield from (1, 2, 5)
    magnitude = 1
    while True:
        yield from (int(m * 10**magnitude) for m in (1, 2, 2.5, 5))
        magnitude += 1


class _YAxis(BaseModel):
    model_config = ConfigDict(frozen=True)

    low: int
    high: int
    step: int


def _y_domain(low: int, high: int) -> _YAxis:
    if low == high:
        step = _nice_step(max(1, high * 0.02))
        bottom = max(0, low - step)
        return _YAxis(low=bottom, high=bottom + 2 * step, step=step)
    pad = (high - low) * tracked_accounts_constants().chart_pad
    lo, hi = max(0.0, low - pad) if low >= 0 else low - pad, high + pad
    return next(fit for step in _steps() if (fit := _y_fit(lo, hi, step)))


def _y_fit(lo: float, hi: float, step: int) -> _YAxis | None:
    unit = next((step // n for n in (4, 2) if step % n == 0), step)
    bottom = math.floor(lo / unit) * unit
    top = math.ceil(hi / unit) * unit
    if (
        top // step - -(-bottom // step) + 1
        > tracked_accounts_constants().chart_max_ticks
    ):
        return None
    return _YAxis(low=bottom, high=top, step=step)


class AccountHistory(BaseModel):
    snapshots: list[Snapshot]

    @property
    def daily(self) -> list[DailyRow]:
        by_day: dict[str, Snapshot] = {}
        for snap in self.snapshots:
            by_day[time.strftime("%Y-%m-%d", time.gmtime(snap.taken_at))] = snap
        rows: list[DailyRow] = []
        previous: Snapshot | None = None
        for day, snap in by_day.items():
            delta = snap.followers - previous.followers if previous else None
            rows.append(DailyRow(day=day, snapshot=snap, delta=delta))
            previous = snap
        return rows

    def follower_chart(
        self,
        days: int,
        rescan_s: float,
        now: float | None = None,
    ) -> FollowerChart:
        since = (now or time.time()) - days * tracked_accounts_constants().day_s
        items = []
        for snapshot in self.snapshots:
            if snapshot.taken_at <= since:
                items.append(snapshot)
        base = items[-1:]
        inside = []
        for each_s_2 in self.snapshots:
            if each_s_2.taken_at > since:
                inside.append(each_s_2)
        daily = days > tracked_accounts_constants().chart_raw_max_days
        if daily:
            by_day = {}
            for each_s in base + inside:
                by_day[_day(each_s.taken_at)] = each_s
            base, inside = [], list(by_day.values())
        gap_s = max(
            2 * rescan_s,
            1.5 * tracked_accounts_constants().day_s if daily else 0,
        )
        return FollowerChart.of(base + inside, daily=daily, gap_s=gap_s)


class AddResult(BaseModel):
    added: list[str]
    existing: int


class AssignCreator(BaseModel):
    ids: list[int] = Field(min_length=1)
    creator: CreatorName = ""


class SelectedAccounts(BaseModel):
    ids: list[int] = Field(min_length=1)


class Notes(BaseModel):
    notes: str = Field(default="", max_length=5000)
