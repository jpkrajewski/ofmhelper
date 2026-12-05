# Copyright (C) 2026 jpkrajewski

from pydantic import BaseModel, ConfigDict

from ofmhelpers.cache import enqueue
from ofmhelpers.config import settings
from ofmhelpers.db.jobs.store import create_job
from ofmhelpers.db.self_links import store as self_links
from ofmhelpers.db.short_links import store as short_links
from ofmhelpers.db.short_links.constants import LinkProviderKey
from ofmhelpers.db.short_links.models import (
    GenerateLinks,
    LinkPage,
    LinkQuery,
    LinkSummary,
    ProviderState,
)
from ofmhelpers.db.short_links.schema import (
    LinkPeriod,
    LinkSort,
    LinksQueued,
    LinkStatus,
)
from ofmhelpers.db.tracked_accounts.schema import TrackedAccount
from ofmhelpers.db.tracked_accounts.store import list_accounts, list_creators
from ofmhelpers.features.jobs.runner import run_job
from ofmhelpers.features.links import keys as link_keys
from ofmhelpers.features.links import sync
from ofmhelpers.features.refusals import NotFoundError, RefusedError
from ofmhelpers.integrations.short_links import (
    Target,
    provider_infos,
    targets,
)


class ListView(BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    page: LinkPage
    summary: LinkSummary
    providers: list[ProviderState]
    targets: dict[str, Target]
    accounts: list[TrackedAccount]
    source_label: str
    period: LinkPeriod
    periods: list[LinkPeriod]
    sorts: type[LinkSort]
    creators: list[str]
    page_sizes: list[int]
    max_generate: int


class Deleting(BaseModel):
    dead: int
    live: list[int]


CREATE_TASK = "links_create"
ADULT_TASK = "links_adult"
DELETE_TASK = "links_delete"


def _period(query: LinkQuery) -> LinkPeriod:
    links = settings.links
    days = (
        query.period
        if query.period in links.periods_days
        else links.default_period_days
    )
    return LinkPeriod(days=days)


def list_view(query: LinkQuery, scope: int) -> ListView:
    links = settings.links
    period = _period(query)
    matching = []
    for link in short_links.list_links(scope):
        if query.matches(link):
            matching.append(link)
    page = LinkPage.of(
        query.ordered(matching, period.days),
        query.page,
        query.per_page or links.default_page_size,
    )
    periods_2 = []
    for periods_day in links.periods_days:
        periods_2.append(LinkPeriod(days=periods_day))
    return ListView(
        page=page,
        summary=LinkSummary.of(matching, period.days),
        providers=link_keys.provider_states(scope),
        targets=dict(targets()),
        accounts=short_links.source_accounts(list_accounts(scope)),
        source_label=short_links.source_label(),
        period=period,
        periods=periods_2,
        sorts=LinkSort,
        creators=list_creators(scope),
        page_sizes=links.page_sizes,
        max_generate=links.max_generate,
    )


def _no_room(state: ProviderState, wanted: int) -> str | None:
    usage = state.usage
    if usage is None or usage.room is None or wanted <= usage.room:
        return None
    if usage.full:
        return (
            f"{state.label} plan is full ({usage.used} / {usage.limit}):"
            " delete links there or upgrade first"
        )
    active = (
        f", {usage.active} / {usage.active_limit} active"
        if usage.active_limit is not None
        else ""
    )
    return (
        f"{state.label} has room for {usage.room} more live link"
        f"{'' if usage.room == 1 else 's'} ({usage.used} / {usage.limit} made{active}):"
        " pick fewer accounts, or free links there first"
    )


def _require_provider(body: GenerateLinks, owner_id: int) -> None:
    if link_keys.api_key(owner_id, body.provider) is None:
        label = provider_infos()[body.provider].label
        msg = f"Add your {label} API key on /account first"
        raise RefusedError(msg)
    if (
        body.provider == LinkProviderKey.SELF
        and body.domain not in self_links.active_hosts(owner_id)
    ):
        msg = "Add this domain on Self links first"
        raise RefusedError(msg)
    items = []
    for provider_state in link_keys.provider_states(owner_id):
        if provider_state.key == body.provider:
            items.append(provider_state)
    [state] = items
    if problem := _no_room(state, len(set(body.account_ids)) or 1):
        raise RefusedError(problem)


def planned(body: GenerateLinks, owner_id: int) -> list[int]:
    if len(body.account_ids) > settings.links.max_generate:
        msg = f"At most {settings.links.max_generate} links at once"
        raise RefusedError(msg)
    _require_provider(body, owner_id)
    if body.creator and body.creator not in list_creators(owner_id):
        msg = "Unknown creator"
        raise NotFoundError(msg)
    mine = {}
    for account in short_links.source_accounts(list_accounts(owner_id)):
        mine[account.id] = account
    if any(i not in mine for i in body.account_ids):
        msg = "Account not tracked"
        raise NotFoundError(msg)
    accounts = []
    for each_i in dict.fromkeys(body.account_ids):
        accounts.append(mine[each_i])
    links = short_links.plan(owner_id, body, accounts)
    return short_links.add_creating(owner_id, body.provider, links)


def assign_creator(ids: list[int], creator: str, scope: int) -> int:
    if creator and creator not in list_creators(scope):
        msg = "Unknown creator"
        raise NotFoundError(msg)
    return short_links.assign_creator(ids, creator or None, scope)


def own_live(scope: int, ids: list[int]) -> list[int]:
    found = short_links.get_links(ids, scope)
    items: list[int] = []
    for found_item in found:
        if found_item.remote_id and not found_item.busy:
            items.append(found_item.id)
    return items


def start_delete(ids: list[int], scope: int) -> Deleting:
    found = short_links.get_links(ids, scope)
    dead = []
    for found_item in found:
        if found_item.status == LinkStatus.FAILED and found_item.remote_id is None:
            dead.append(found_item.id)
    live = []
    for each_x in found:
        if each_x.remote_id and not each_x.busy:
            live.append(each_x.id)
    short_links.removed(dead)
    if live:
        short_links.set_status(live, LinkStatus.DELETING)
    return Deleting(dead=len(dead), live=live)


def generate(body: GenerateLinks, owner_id: int) -> LinksQueued:
    ids = planned(body, owner_id)
    params = {"provider": body.provider, "link_ids": ids}
    job_id = create_job(CREATE_TASK, params, actor=str(owner_id))
    enqueue(run_job, (job_id, sync.create_links, {"user_id": owner_id, **params}))
    return LinksQueued(count=len(ids))


def gate(ids: list[int], scope: int) -> LinksQueued:
    live = own_live(scope, ids)
    if live:
        job_id = create_job(ADULT_TASK, {"link_ids": live}, actor=str(scope))
        enqueue(
            run_job,
            (job_id, sync.enable_adult, {"user_id": scope, "link_ids": live}),
        )
    return LinksQueued(count=len(live))


def delete(ids: list[int], scope: int) -> LinksQueued:
    found = start_delete(ids, scope)
    if found.live:
        job_id = create_job(DELETE_TASK, {"link_ids": found.live}, actor=str(scope))
        enqueue(
            run_job,
            (job_id, sync.delete_links, {"user_id": scope, "link_ids": found.live}),
        )
    return LinksQueued(count=found.dead + len(found.live))


def sync_now(scope: int) -> LinksQueued:
    return LinksQueued(count=len(sync.sync_now(scope)))
