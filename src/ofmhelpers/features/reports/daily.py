# Copyright (C) 2026 jpkrajewski

import logging
import time
from urllib.parse import urlsplit
lazy from datetime import date

from pydantic import BaseModel, ConfigDict, Field

from ofmhelpers.cache import get_text, set_text
from ofmhelpers.config import settings
from ofmhelpers.db.chats.schema import ChatPlatform
from ofmhelpers.db.documents.report_runs import DayCount
from ofmhelpers.db.report_runs import store as report_runs
from ofmhelpers.db.short_links import store as link_store
from ofmhelpers.db.short_links.schema import LinkSyncKey, ctr
from ofmhelpers.db.tracked_accounts.store import list_accounts
from ofmhelpers.db.users import store as users
from ofmhelpers.features.events import Event, emit, listening
from ofmhelpers.features.links import keys as link_keys
from ofmhelpers.features.links.sync import sync_links
from ofmhelpers.features.reports import clicks, hours, mass
from ofmhelpers.features.reports.constants import reports_constants
from ofmhelpers.features.reports.fan_sites import FanSite, fan_sites
from ofmhelpers.features.reports.format import compact, money, percent, window_title
from ofmhelpers.features.reports.schedule import Due, due, local
from ofmhelpers.integrations.senders.constants import senders_constants
from ofmhelpers.integrations.short_links.providers import link_providers
lazy from ofmhelpers.db.report_runs.models import ReportRun
lazy from ofmhelpers.db.short_links.models import ShortLink

logger = logging.getLogger(__name__)

NAME = "daily"
_FAN_PLATFORMS = {p.value: p for p in (ChatPlatform.FANVUE, ChatPlatform.STACKED)}


class ModelRow(BaseModel):
    name: str
    has_links: bool = False
    views: int = 0
    clicks: int = 0
    links: list[tuple[str, int]] = Field(default_factory=list)
    subs: int | None = None
    cents: int | None = None

    def add_fan(self, subs: int, cents: int) -> None:
        self.subs = (self.subs or 0) + subs
        self.cents = (self.cents or 0) + cents

    def _link_lines(self) -> list[str]:
        ranked = sorted(self.links, key=lambda link: (-link[1], link[0]))
        lines = []
        for address, n in ranked[: reports_constants().max_links]:
            lines.append(f"- {address}: {compact(n)}")
        if len(ranked) > reports_constants().max_links:
            lines.append(f"- and {len(ranked) - reports_constants().max_links} more")
        return lines

    def lines(self) -> list[str]:
        has_clicks = self.has_links
        none = reports_constants().none
        conversion = (
            self.subs / self.clicks * 100
            if self.subs is not None and has_clicks and self.clicks
            else None
        )
        return [
            f"{self.name}:",
            f"Clicks: {compact(self.clicks) if has_clicks else none}",
            *self._link_lines(),
            f"Subs: {compact(self.subs)}",
            f"CTR: {percent(ctr(self.views, self.clicks)) if has_clicks else none}",
            f"Conversion rate: {percent(conversion)}",
            f"Sales: {money(self.cents)}",
        ]


def _profile(link: ShortLink) -> str | None:
    first = urlsplit(link.destination).path.strip("/").split("/")[0]
    return first.removeprefix("@") or None


class _Fan(BaseModel):
    model_config = ConfigDict(frozen=True)
    platform: ChatPlatform
    username: str


def _fan(platform: ChatPlatform, username: str) -> _Fan:
    return _Fan(platform=platform, username=username.casefold())


class _ModelTable:
    def __init__(self) -> None:
        self.rows: dict[str, ModelRow] = {}
        self.named: set[str] = set()
        self.owner: dict[_Fan, str] = {}

    def add_link(self, link: ShortLink, got: DayCount) -> None:
        profile = _profile(link)
        name = link.creator or profile or "Other"
        if link.creator:
            self.named.add(name)
        row = self.rows.setdefault(name, ModelRow(name=name))
        row.has_links = True
        row.views += got.views
        row.clicks += got.clicks
        if got.clicks > 0:
            row.links.append((f"{link.domain}/{link.slug}", got.clicks))
        platform = _FAN_PLATFORMS.get(link.target or "")
        if platform is not None and profile:
            self._claim(_fan(platform, profile), name)

    def _claim(self, fan: _Fan, name: str) -> None:
        owner = self.owner
        if fan not in owner or (name in self.named and owner[fan] not in self.named):
            owner[fan] = name

    def add_fan_sites(self, since: float, until: float) -> None:
        sites: dict[ChatPlatform, FanSite] = {}
        for site in fan_sites(since, until):
            sites[site.platform] = site
        usernames: dict[_Fan, str] = {}
        for site in sites.values():
            for username in site.models():
                fan = _fan(site.platform, username)
                usernames[fan] = username
                if fan not in self.owner:
                    self.owner[fan] = f"@{username}"
                    self.rows.setdefault(
                        self.owner[fan],
                        ModelRow(name=self.owner[fan]),
                    )
        by_username = sorted(self.owner.items(), key=lambda item: item[0].username)
        for fan, name in sorted(by_username, key=lambda item: item[0].platform):
            found = sites[fan.platform].stats(usernames.get(fan, fan.username))
            if found is not None:
                self.rows[name].add_fan(found.subs, found.cents)

    def sorted_rows(self) -> list[ModelRow]:
        return sorted(
            self.rows.values(),
            key=lambda row: (-row.clicks, -(row.cents or 0), row.name),
        )


def _model_rows(
    links: list[ShortLink],
    counts: dict[int, DayCount],
    since: float,
    until: float,
) -> list[ModelRow]:
    table = _ModelTable()
    for link in links:
        table.add_link(link, counts.get(link.id, DayCount()))
    table.add_fan_sites(since, until)
    return table.sorted_rows()


def _views_blocks() -> list[str]:
    per_model: dict[str, list[tuple[str, int]]] = {}
    for account in list_accounts(users.agency_id()):
        change = account.views(1)
        if change is not None:
            link = account.profile_url.rstrip("/")
            per_model.setdefault(
                account.creator or reports_constants().no_model,
                [],
            ).append(
                (link, change.views),
            )
    blocks = []
    for name, found in sorted(
        per_model.items(),
        key=lambda item: (-sum(v for _, v in item[1]), item[0]),
    ):
        found.sort(key=lambda pair: (-pair[1], pair[0]))
        total = sum(views for _, views in found)
        lines = [f"{name} (Total: {compact(total)}):"]
        items = []
        for each_link, each_views in found:
            items.append(f"{each_link}: {compact(each_views)}")
        lines += items
        blocks.append("\n".join(lines))
    return blocks or ["No account scanned in the last 24h"]


def _pieces(chunk: str) -> list[str]:
    if len(chunk) <= senders_constants().max_text:
        return [chunk]
    pieces: list[list[str]] = [[]]
    for line in chunk.split("\n"):
        if (
            pieces[-1]
            and len("\n".join([*pieces[-1], line])) > senders_constants().max_text
        ):
            pieces.append([])
        pieces[-1].append(line)
    join_results: list[str] = []
    for piece in pieces:
        join_results.append("\n".join(piece))
    return join_results


def _events(
    name: str,
    title: str,
    chunks: list[str],
    key: str | None = None,
    replaces: str | None = None,
) -> list[Event]:
    parts: list[list[str]] = [[]]
    for chunk in (piece for whole in chunks for piece in _pieces(whole)):
        if (
            parts[-1]
            and len("\n\n".join([*parts[-1], chunk])) > senders_constants().max_text
        ):
            parts.append([])
        parts[-1].append(chunk)
    many = len(parts) > 1
    events_2: list[Event] = []
    for n, part in enumerate(parts, start=1):
        events_2.append(
            Event(
                name=name,
                title=f"{title} ({n}/{len(parts)}):" if many else f"{title}:",
                text="\n\n".join(part),
                key=f"{key}:{n}" if key else None,
                replaces=(replaces if n == 1 else f"{replaces}:{n}")
                if replaces
                else None,
            ),
        )
    return events_2


class _ModelsBlock(BaseModel):
    model_config = ConfigDict(frozen=True)
    title: str
    chunks: list[str]


def _models_block(
    links: list[ShortLink],
    previous: ReportRun,
    now: float,
) -> _ModelsBlock:
    window = window_title(local(previous.ran_at), local(now))
    gained: dict[int, DayCount] = {}
    for link in links:
        gained[link.id] = clicks.gained(link, previous.marks, previous.ran_at)
    rows = _model_rows(links, gained, previous.ran_at, now)
    return _ModelsBlock(title=f"Clicks / Rev ({window})", chunks=_model_chunks(rows))


def _model_chunks(rows: list[ModelRow]) -> list[str]:
    join_results = []
    for row in rows:
        join_results.append("\n".join(row.lines()))
    return join_results or ["No models yet"]


def build(links: list[ShortLink], previous: ReportRun, now: float) -> list[Event]:
    day = local(now).date().isoformat()
    models_block = _models_block(links, previous, now)
    title, models = models_block.title, models_block.chunks

    def events(
        block: str,
        title: str,
        chunks: list[str],
        replaces: str | None = None,
    ) -> list[Event]:
        return _events(
            f"reports.daily.{block}",
            title,
            chunks,
            f"reports.daily:{day}:{block}",
            replaces,
        )

    return [
        *events("models", title, models),
        *events("views", "Views (last 24H)", _views_blocks()),
        *events(
            "chatting",
            "Chatting",
            ["\n".join(mass.lines(previous.ran_at, now))],
            mass.SLOT,
        ),
    ]


def money_now(now: float | None = None) -> list[Event]:
    now = time.time() if now is None else now
    owner = users.agency_id()
    links = link_store.list_links(owner)
    read = hours.last_day(links, owner, now)
    rows = _model_rows(
        links,
        read.counts,
        hours.window_start(now).timestamp(),
        now,
    )
    chunks = _model_chunks(rows)
    items = []
    for label in read.unread:
        items.append(f"{label}: clicks could not be read right now")
    chunks += items
    return _events("reports.money", "Clicks / Rev (Last 24H)", chunks)


def _fresh_links(owner: int) -> list[ShortLink]:
    keyed = []
    for provider in link_providers():
        if link_keys.api_key(owner, provider):
            keyed.append(LinkSyncKey(user_id=owner, provider=provider))
    if settings.links.syncing_in_background(production=settings.infra.production):
        link_store.mark_due(owner)
        for key in link_store.claim_due(keyed):
            sync_links(key.user_id, key.provider)
    return link_store.list_links(owner)


def run(now: float | None = None) -> Due:
    now = time.time() if now is None else now
    if not listening() or get_text(reports_constants().failed_key):
        return Due.NOTHING
    last = report_runs.last_run(NAME)
    planned = due(now, last)
    if planned.action == Due.NOTHING:
        return planned.action
    try:
        return _run(now, last, planned.action, planned.day)
    except Exception:
        set_text(reports_constants().failed_key, "1", reports_constants().failed_s)
        raise


def _run(now: float, last: ReportRun | None, action: Due, day: date) -> Due:
    links = _fresh_links(users.agency_id())
    marks = clicks.marks(links, now)
    if action == Due.BASELINE or last is None:
        report_runs.claim(NAME, day, now, sent=False, marks=marks)
        logger.info("daily report: baseline taken for %s", day)
        return Due.BASELINE
    events = build(links, last, now)
    if not report_runs.claim(NAME, day, now, sent=True, marks=marks):
        return Due.NOTHING
    for event in events:
        emit(event)
    logger.info("daily report for %s: %d events", day, len(events))
    return action
