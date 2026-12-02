# Copyright (C) 2026 jpkrajewski

from pydantic import BaseModel, ConfigDict

from ofmhelpers.config import settings
from ofmhelpers.db.devices.catalog import tracked_services
from ofmhelpers.db.devices.models import PhonesByAccount
from ofmhelpers.db.devices.store import phones_by_account
from ofmhelpers.db.short_links.models import ShortLink
from ofmhelpers.db.short_links.schema import LinkPeriod
from ofmhelpers.db.short_links.store import links_by_account
from ofmhelpers.db.tracked_accounts import store
from ofmhelpers.db.tracked_accounts.schema import (
    AccountPage,
    AccountQuery,
    AccountSort,
    AccountSummary,
    AddResult,
    FollowerChart,
    Period,
    TopPosts,
    TrackedAccount,
)
from ofmhelpers.features.accounts.tracker import queue_due_scans
from ofmhelpers.features.cookies import jar as cookie_jar
from ofmhelpers.features.refusals import NotFoundError, RefusedError
from ofmhelpers.integrations.socials import platforms
from ofmhelpers.integrations.socials.platforms.base import Platform
lazy from ofmhelpers.db.tracked_accounts.models import AddAccounts


class ListView(BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    page: AccountPage
    phones: PhonesByAccount
    phone_platforms: list[str]
    links: dict[int, list[ShortLink]]
    link_period: LinkPeriod
    summary: AccountSummary
    ask_for_cookies: bool
    syncing: bool
    period: Period
    periods: list[Period]
    sorts: type[AccountSort]
    platforms: dict[str, Platform]
    creators: list[str]
    page_sizes: list[int]
    max_add: int


class AnalyticsView(BaseModel):
    account: TrackedAccount
    chart: FollowerChart
    top: TopPosts
    ask_for_cookies: bool
    period: Period
    periods: list[Period]


def _period(query: AccountQuery) -> Period:
    accounts = settings.accounts
    days = (
        query.period
        if query.period in accounts.periods_days
        else accounts.default_period_days
    )
    return Period(days=days)


def _periods() -> list[Period]:
    periods_2: list[Period] = []
    for periods_day in settings.accounts.periods_days:
        periods_2.append(Period(days=periods_day))
    return periods_2


def _ask_for_cookies(user_id: int, *, limited: bool) -> bool:
    return limited and cookie_jar.saved(user_id) is None


def list_view(query: AccountQuery, scope: int) -> ListView:
    accounts_item = settings.accounts
    period = _period(query)
    mine = store.list_accounts(scope)
    matching = []
    for mine_item in mine:
        if query.matches(mine_item):
            matching.append(mine_item)
    accounts = query.ordered(matching, period.days)
    page = AccountPage.of(
        accounts,
        query.page,
        query.per_page or accounts_item.default_page_size,
    )
    summary = AccountSummary.of(matching, period.days)
    links_2 = {}
    for account_links in links_by_account(scope):
        links_2[account_links.account_id] = account_links.links
    return ListView(
        page=page,
        phones=phones_by_account(page.rows, scope),
        phone_platforms=list(tracked_services()),
        links=links_2,
        link_period=LinkPeriod(days=period.days),
        summary=summary,
        ask_for_cookies=_ask_for_cookies(scope, limited=summary.limited > 0),
        syncing=any(a.syncing for a in mine),
        period=period,
        periods=_periods(),
        sorts=AccountSort,
        platforms=dict(platforms()),
        creators=store.list_creators(scope),
        page_sizes=accounts_item.page_sizes,
        max_add=accounts_item.max_add,
    )


def analytics_view(account_id: int, query: AccountQuery, scope: int) -> AnalyticsView:
    account = store.get_account(account_id, scope)
    if account is None:
        msg = "Account not tracked"
        raise NotFoundError(msg)
    accounts = settings.accounts
    period = _period(query)
    history = store.get_history(account_id)
    return AnalyticsView(
        account=account,
        chart=history.follower_chart(period.days, accounts.rescan_interval_s),
        top=account.top_posts(period.days, accounts.top_posts),
        ask_for_cookies=_ask_for_cookies(
            scope,
            limited=bool(account.metrics and account.metrics.limited),
        ),
        period=period,
        periods=_periods(),
    )


def add(body: AddAccounts, owner_id: int) -> AddResult:
    try:
        handles = body.parsed()
    except ValueError as exc:
        raise RefusedError(str(exc)) from exc
    if not handles:
        msg = "Add at least one account"
        raise RefusedError(msg)
    if len(handles) > settings.accounts.max_add:
        msg = f"At most {settings.accounts.max_add} accounts at once"
        raise RefusedError(msg)
    added = []
    for handle in handles:
        if store.track(body.platform, handle, body.creator or None, user_id=owner_id):
            added.append(handle)
    queue_due_scans()
    return AddResult(added=added, existing=len(handles) - len(added))


def set_notes(account_id: int, notes: str, scope: int) -> None:
    if not store.set_notes(account_id, notes, scope):
        msg = "Account not tracked"
        raise NotFoundError(msg)


def assign_creator(account_ids: list[int], creator: str, scope: int) -> int:
    return store.assign_creator(account_ids, creator or None, scope)
