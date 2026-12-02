# Copyright (C) 2026 jpkrajewski

import logging
from datetime import timedelta
lazy from collections.abc import Callable

from ofmhelpers.cache import enqueue
from ofmhelpers.config import settings
from ofmhelpers.db.short_links import store
from ofmhelpers.db.short_links.schema import LinkStatus, LinkSyncKey, utc_today
from ofmhelpers.db.tracked_accounts.store import list_accounts
from ofmhelpers.features.links import keys
from ofmhelpers.features.links.constants import links_constants
from ofmhelpers.integrations.short_links import (
    AuthError,
    LinkError,
    NewLink,
    QuotaError,
    RateLimitedError,
    SlugTakenError,
    UngatedError,
    provider_infos,
)
from ofmhelpers.integrations.short_links.providers import link_providers
lazy from ofmhelpers.db.short_links.models import ShortLink
lazy from ofmhelpers.integrations.short_links.providers import LinkProvider

logger = logging.getLogger(__name__)
_STOPS = (AuthError, QuotaError, RateLimitedError)


def _regate(found: LinkProvider, user_id: int, provider: str) -> None:
    for link in store.list_links(user_id):
        if link.provider != provider or link.adult is not False or not link.remote_id:
            continue
        try:
            found.enable_adult(link.remote_id)
        except LinkError as exc:
            logger.warning(
                "%s: 18+ gate on %s failed: %s",
                provider,
                link.address,
                exc,
                exc_info=True,
            )
            continue
        store.gated([link.id])


def sync_links(user_id: int, provider: str) -> None:
    found = keys.client(user_id, provider)
    if found is None:
        store.sync_failed(user_id, provider, "No API key")
        return
    end = utc_today()
    days = min(settings.links.history_days, provider_infos()[provider].max_history_days)
    start = end - timedelta(days=days - 1)
    try:
        usage = found.usage()
        listing = found.list_links()
        if not listing.complete:
            logger.warning(
                "%s sync of user %s: some links could not be read, none deleted",
                provider,
                user_id,
            )
        remote_ids = []
        for link in listing.links:
            remote_ids.append(link.remote_id)
        daily = found.daily(remote_ids, start, end)
        accounts = store.source_accounts(list_accounts(user_id))
        store.record_sync(user_id, provider, listing, daily, accounts)
        _regate(found, user_id, provider)
    except LinkError as exc:
        logger.warning(
            "%s sync of user %s failed: %s",
            provider,
            user_id,
            exc,
            exc_info=True,
        )
        store.sync_failed(user_id, provider, str(exc))
        return
    except Exception:
        logger.exception("%s sync of user %s failed", provider, user_id)
        store.sync_failed(user_id, provider, "Sync failed: try again later")
        return
    store.synced(user_id, provider, usage)
    logger.info(
        "%s: synced %d link(s) of user %s",
        provider,
        len(listing.links),
        user_id,
    )


def _make(provider: LinkProvider, link: ShortLink, taken: set[str]) -> None:
    rules = provider_infos()[link.provider].slug
    base, slug, n = link.slug, link.slug, 1
    for _ in range(links_constants().slug_tries + 1):
        try:
            made = provider.create(
                NewLink(
                    slug=slug,
                    domain=link.domain,
                    destination=link.destination,
                    title=f"@{link.account_handle}" if link.account_handle else slug,
                ),
            )
        except SlugTakenError:  # silent: taken: the next number is tried
            taken.add(slug)
            while slug in taken:
                n += 1
                slug = rules.numbered(base, n)
            store.set_slug(link.id, slug)
            taken.add(slug)
            continue
        except UngatedError as exc:
            logger.warning("%s: live without the 18+ gate", link.address, exc_info=True)
            store.created(link.id, exc.remote)
            store.set_status([link.id], LinkStatus.ACTIVE, str(exc))
            return
        store.created(link.id, made)
        return
    msg = f"{link.provider_label}: every slug tried for {base} is taken"
    raise SlugTakenError(msg)


def create_links(user_id: int, provider: str, link_ids: list[int]) -> None:
    links = []
    for each_x_3 in store.get_links(link_ids, user_id):
        if each_x_3.status == LinkStatus.CREATING:
            links.append(each_x_3)
    found = keys.client(user_id, provider)
    if found is None:
        items = []
        for each_x in links:
            items.append(each_x.id)
        store.failed(items, "No API key: add one on /account")
        return
    try:
        for done, link in enumerate(links):
            taken = store.taken_slugs(user_id, provider, link.domain) - {link.slug}
            try:
                _make(found, link, taken)
            except _STOPS as exc:
                logger.warning(
                    "%s: stopped after %d link(s): %s",
                    provider,
                    done,
                    exc,
                    exc_info=True,
                )
                items_2 = []
                for each_x_2 in links[done:]:
                    items_2.append(each_x_2.id)
                store.failed(items_2, str(exc))
                break
            except LinkError as exc:
                logger.warning(
                    "%s: making %s failed: %s",
                    provider,
                    link.address,
                    exc,
                    exc_info=True,
                )
                store.failed([link.id], str(exc))
            except Exception as exc:
                logger.exception("%s: making %s failed", provider, link.address)
                store.failed([link.id], f"Failed: {exc}")
    finally:
        sync_now(user_id, provider)


def _clients(user_id: int) -> Callable[[str], LinkProvider | None]:
    made: dict[str, LinkProvider | None] = {}

    def client(provider: str) -> LinkProvider | None:
        if provider not in made:
            made[provider] = keys.client(user_id, provider)
        return made[provider]

    return client


def enable_adult(user_id: int, link_ids: list[int]) -> None:
    client = _clients(user_id)
    for link in store.get_links(link_ids, user_id):
        found = client(link.provider)
        if found is None or link.remote_id is None:
            continue
        try:
            found.enable_adult(link.remote_id)
        except LinkError as exc:
            logger.warning(
                "adult gate of %s failed: %s",
                link.address,
                exc,
                exc_info=True,
            )
            store.set_status([link.id], link.status, str(exc))
            continue
        store.gated([link.id])


def delete_links(user_id: int, link_ids: list[int]) -> None:
    client = _clients(user_id)
    try:
        for link in store.get_links(link_ids, user_id):
            found = client(link.provider)
            if link.remote_id is None:
                store.removed([link.id])
                continue
            if found is None:
                store.set_status(
                    [link.id],
                    LinkStatus.ACTIVE,
                    "No API key: add one on /account",
                )
                continue
            try:
                found.delete(link.remote_id)
            except LinkError as exc:
                logger.warning(
                    "deleting %s failed: %s",
                    link.address,
                    exc,
                    exc_info=True,
                )
                store.set_status([link.id], LinkStatus.ACTIVE, str(exc))
                continue
            store.removed([link.id])
    finally:
        sync_now(user_id)


def _queue(wanted: list[LinkSyncKey]) -> list[LinkSyncKey]:
    due = store.claim_due(wanted)
    for key in due:
        enqueue(sync_links, (key.user_id, key.provider))
    if due:
        logger.info("syncing links of %d (user, provider) pair(s)", len(due))
    return due


def queue_due_syncs() -> list[LinkSyncKey]:
    link_sync_keys = []
    for key in keys.keyed():
        link_sync_keys.append(LinkSyncKey(user_id=key.user_id, provider=key.provider))
    return _queue(
        link_sync_keys,
    )


def sync_now(user_id: int, provider: str | None = None) -> list[LinkSyncKey]:
    store.mark_due(user_id, provider)
    link_sync_keys = []
    for key in link_providers():
        if (provider is None or key == provider) and keys.api_key(user_id, key):
            link_sync_keys.append(LinkSyncKey(user_id=user_id, provider=key))
    return _queue(
        link_sync_keys,
    )
