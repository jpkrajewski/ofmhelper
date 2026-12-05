# Copyright (C) 2026 jpkrajewski

from datetime import date, timedelta
from functools import lru_cache
lazy from collections.abc import Collection

from ofmhelpers.config import settings
from ofmhelpers.db.short_links.catalog import (
    RemoteLink,
    Usage,
    detect_target,
    provider_infos,
    targets,
)
from ofmhelpers.db.short_links.catalog.schema import SlugScope
from ofmhelpers.db.short_links.constants import LinkProviderKey, short_links_constants
from ofmhelpers.db.short_links.models import AccountLinks, ProviderState, ShortLink
from ofmhelpers.db.short_links.repository import ShortLinkRepository
from ofmhelpers.db.short_links.schema import LinkStatus, PlannedLink, utc_today
from ofmhelpers.db.tracked_accounts.models import names_of
lazy from ofmhelpers.db.short_links.catalog import LinkDays
lazy from ofmhelpers.db.short_links.catalog.schema import RemoteListing
lazy from ofmhelpers.db.short_links.models import GenerateLinks
lazy from ofmhelpers.db.short_links.schema import LinkSyncKey
lazy from ofmhelpers.db.tracked_accounts.schema import TrackedAccount


@lru_cache(maxsize=1)
def _repository() -> ShortLinkRepository:
    return ShortLinkRepository()


def _since() -> date:
    return utc_today() - timedelta(days=settings.links.history_days - 1)


def list_links(owner: int | None = None) -> list[ShortLink]:
    links_2: list[ShortLink] = []
    for link in _repository().list_all(owner, _since()):
        if link.provider in provider_infos():
            links_2.append(link)
    return links_2


def get_links(ids: list[int], owner: int | None = None) -> list[ShortLink]:
    links_2: list[ShortLink] = []
    for link in _repository().by_ids(ids, owner):
        if link.provider in provider_infos():
            links_2.append(link)
    return links_2


def links_by_account(owner: int | None = None) -> list[AccountLinks]:
    found: dict[int, AccountLinks] = {}
    for link in list_links(owner):
        if link.account_id is not None and link.status in (
            LinkStatus.ACTIVE,
            LinkStatus.INACTIVE,
        ):
            found.setdefault(
                link.account_id,
                AccountLinks(account_id=link.account_id, links=[]),
            ).links.append(link)
    return list(found.values())


def _counted(links: list[ShortLink]) -> int:
    total = 0
    for link in links:
        if link.status in LinkStatus.counted():
            total += 1
    return total


def _local_usage(usage: Usage | None, links: list[ShortLink]) -> Usage | None:
    if usage is None:
        return None
    return Usage(
        used=_counted(links),
        limit=usage.limit,
        active=(
            sum(
                1 for x in links if x.status in (LinkStatus.ACTIVE, LinkStatus.CREATING)
            )
            if usage.active is not None
            else None
        ),
        active_limit=usage.active_limit,
    )


def provider_states(
    user_id: int,
    keyed: Collection[str],
    own_hosts: list[str],
) -> list[ProviderState]:
    syncs = {}
    for provider_sync in _repository().syncs(user_id):
        syncs[provider_sync.provider] = provider_sync
    links = list_links(user_id)
    states = []
    for key, info in provider_infos().items():
        sync = syncs.get(key)
        has_key = key in keyed
        items = []
        for link in links:
            if link.provider == key:
                items.append(link)
        states.append(
            ProviderState(
                key=key,
                label=info.label,
                domains=own_hosts
                if key == LinkProviderKey.SELF
                else list(info.domains),
                has_key=has_key,
                synced_at=sync.synced_at if sync else None,
                syncing=has_key
                and sync is not None
                and (sync.synced_at is None or sync.claimed_at is not None),
                error=sync.error if sync else None,
                usage=_local_usage(
                    sync.usage if sync else None,
                    items,
                ),
            ),
        )
    return states


def account_slug(provider: str, handle: str) -> str:
    return provider_infos()[provider].slug.make(handle)


def plan(
    user_id: int,
    form: GenerateLinks,
    accounts: list[TrackedAccount],
) -> list[PlannedLink]:
    rules = provider_infos()[form.provider].slug
    taken = taken_slugs(user_id, form.provider, form.domain)
    destination = str(form.destination)
    names: dict[int | None, str] = {}
    for account in accounts:
        names[account.id] = account.handle
    if not names:
        names[None] = targets()[form.target].profile_name(destination)
    planned: list[PlannedLink] = []
    for account_id, name in names.items():
        base = rules.make(name)
        slug, n = base, 1
        while slug in taken:
            n += 1
            slug = rules.numbered(base, n)
        taken.add(slug)
        planned.append(
            PlannedLink(
                slug=slug,
                domain=form.domain,
                destination=destination,
                target=form.target,
                account_id=account_id,
                creator=form.creator,
            ),
        )
    return planned


def add_creating(user_id: int, provider: str, links: list[PlannedLink]) -> list[int]:
    return _repository().add_creating(user_id, provider, links)


def created(link_id: int, remote: RemoteLink) -> None:
    _repository().created(link_id, remote)


def failed(link_ids: list[int], error: str) -> None:
    _repository().set_status(link_ids, LinkStatus.FAILED, error)


def set_status(
    link_ids: list[int],
    status: LinkStatus,
    error: str | None = None,
) -> None:
    _repository().set_status(link_ids, status, error)


def taken_slugs(user_id: int, provider: str, domain: str) -> set[str]:
    if provider == LinkProviderKey.SELF:
        return set(_repository().slugs_on_domain(provider, domain))
    per_domain = provider_infos()[provider].slug.unique_per == SlugScope.DOMAIN
    unique_slugs: set[str] = set()
    for taken in _repository().taken(user_id, provider):
        if not per_domain or taken.domain == domain:
            unique_slugs.add(taken.slug)
    return unique_slugs


def set_slug(link_id: int, slug: str) -> None:
    _repository().set_slug(link_id, slug)


def set_destination(link_id: int, owner: int, destination: str) -> None:
    _repository().set_destination(
        link_id,
        owner,
        destination,
        detect_target(destination),
    )


def gated(link_ids: list[int]) -> None:
    _repository().set_adult(link_ids)


def removed(link_ids: list[int]) -> None:
    _repository().remove(link_ids)


def assign_creator(
    link_ids: list[int],
    creator: str | None,
    owner: int | None = None,
) -> int:
    return _repository().set_creator(link_ids, creator, owner)


def record_sync(
    user_id: int,
    provider: str,
    listing: RemoteListing,
    days: list[LinkDays],
    accounts: list[TrackedAccount],
) -> None:
    by_slug = {}
    for account in accounts:
        by_slug[account_slug(provider, account.handle)] = account.id
    items = []
    for link in listing.links:
        item = link.model_dump()
        item["target"] = detect_target(link.destination)
        items.append(item)
    mapping = {}
    for day in days:
        model_dump_results = []
        for day_item in day.days:
            model_dump_results.append(day_item.model_dump(mode="json"))
        mapping[day.remote_id] = model_dump_results
    _repository().record_sync(
        user_id,
        provider,
        items,
        mapping,
        by_slug,
        settings.links.create_ttl_s,
        drop_unlisted=listing.complete,
    )


def claim_due(pairs: list[LinkSyncKey]) -> list[LinkSyncKey]:
    links = settings.links
    return _repository().claim_due(pairs, links.sync_interval_s, links.claim_ttl_s)


def mark_due(user_id: int, provider: str | None = None) -> None:
    _repository().mark_due(user_id, provider)


def synced(user_id: int, provider: str, usage: Usage | None) -> None:
    _repository().synced(user_id, provider, usage)


def sync_failed(user_id: int, provider: str, error: str) -> None:
    _repository().sync_failed(user_id, provider, error)


def source_accounts(accounts: list[TrackedAccount]) -> list[TrackedAccount]:
    items: list[TrackedAccount] = []
    for account in accounts:
        if account.platform == short_links_constants().source_platform:
            items.append(account)
    return items


def source_label() -> str:
    return names_of(short_links_constants().source_platform).label
