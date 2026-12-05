# Copyright (C) 2026 jpkrajewski

import time
from datetime import UTC, date, datetime, timedelta
from typing import Any

from pydantic import BaseModel, ConfigDict
from sqlalchemy import and_, delete, func, null, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
lazy from sqlalchemy.orm import Session

from ofmhelpers.db.cached_repository import CachedRepository, cached, invalidates_cache
from ofmhelpers.db.devices.repository import DuplicateError
from ofmhelpers.db.models import (
    CreatorRow,
    LinkSyncRow,
    SelfLinkDomainRow,
    ShortLinkDayRow,
    ShortLinkRow,
    TrackedAccountRow,
)
from ofmhelpers.db.owner_scope import mine
from ofmhelpers.db.record_mapping import records_from_rows
from ofmhelpers.db.session import session_scope
from ofmhelpers.db.short_links.catalog import DayStat, RemoteLink, Usage
from ofmhelpers.db.short_links.constants import LinkProviderKey
from ofmhelpers.db.short_links.models import LinkSync, SelfLink, ShortLink
from ofmhelpers.db.short_links.schema import (
    BridgeTarget,
    CreatedLink,
    DomainStatus,
    LinkAddress,
    LinkStatus,
    LinkSyncKey,
)
lazy from ofmhelpers.db.short_links.schema import PlannedLink

LIVE = (LinkStatus.ACTIVE, LinkStatus.INACTIVE)

_LINKS = (
    select(ShortLinkRow, CreatorRow.name, TrackedAccountRow.handle)
    .outerjoin(CreatorRow, ShortLinkRow.creator_id == CreatorRow.id)
    .outerjoin(TrackedAccountRow, ShortLinkRow.account_id == TrackedAccountRow.id)
)


def _link(
    row: ShortLinkRow,
    creator: str | None,
    handle: str | None,
    days: list[DayStat] | None = None,
) -> ShortLink:
    return ShortLink.model_validate(
        {
            "id": row.id,
            "user_id": row.user_id,
            "provider": row.provider,
            "remote_id": row.remote_id,
            "slug": row.slug,
            "domain": row.domain,
            "url": row.url,
            "destination": row.destination,
            "target": row.target,
            "creator": creator,
            "account_id": row.account_id,
            "account_handle": handle,
            "status": row.status,
            "adult": row.adult,
            "error": row.error,
            "created_at": row.created_at.timestamp(),
            "days": days or [],
        },
    )


class _LinkDay(BaseModel):
    model_config = ConfigDict(frozen=True)

    link_id: int
    stat: DayStat


def _days(s: Session, link_ids: list[int], since: date) -> list[_LinkDay]:
    if not link_ids:
        return []
    day = ShortLinkDayRow
    rows = s.execute(
        select(day.link_id, day.day, day.views, day.clicks)
        .where(day.link_id.in_(link_ids), day.day >= since)
        .order_by(day.day),
    ).all()
    __link_days: list[_LinkDay] = []
    for link_id, d, views, clicks in rows:
        __link_days.append(
            _LinkDay(link_id=link_id, stat=DayStat(day=d, views=views, clicks=clicks)),
        )
    return __link_days


def _taken(exc: IntegrityError) -> None:
    text = str(exc.orig)
    if "uq_short_links_address" in text or "uq_short_links_self_address" in text:
        msg = "That address is already taken"
        raise DuplicateError(msg) from exc


def _creator_of_account(s: Session, account_id: int | None) -> int | None:
    if account_id is None:
        return None
    return s.execute(
        select(TrackedAccountRow.creator_id).where(TrackedAccountRow.id == account_id),
    ).scalar_one_or_none()


class ShortLinkRepository(CachedRepository):
    cache_namespace = "short_link"

    def list_all(self, owner: int | None, since: date) -> list[ShortLink]:
        with session_scope() as s:
            rows = s.execute(
                _LINKS.where(*mine(ShortLinkRow.user_id, owner)).order_by(
                    ShortLinkRow.created_at.desc(),
                    ShortLinkRow.id.desc(),
                ),
            ).all()
            days: dict[int, list[DayStat]] = {}
            items = []
            for row_item in rows:
                items.append(row_item[0].id)
            for entry in _days(s, items, since):
                days.setdefault(entry.link_id, []).append(entry.stat)
            _links: list[ShortLink] = []
            for row, creator, handle in rows:
                _links.append(_link(row, creator, handle, days.get(row.id)))
            return _links

    def by_ids(self, ids: list[int], owner: int | None = None) -> list[ShortLink]:
        with session_scope() as s:
            rows = s.execute(
                _LINKS.where(
                    ShortLinkRow.id.in_(ids),
                    *mine(ShortLinkRow.user_id, owner),
                ).order_by(ShortLinkRow.id),
            ).all()
            _links: list[ShortLink] = []
            for row_item in rows:
                _links.append(_link(*row_item))
            return _links

    def active_self_link(self, host: str, slug: str) -> BridgeTarget | None:
        link, dom = ShortLinkRow, SelfLinkDomainRow
        with session_scope() as s:
            row = s.execute(
                select(link.id, link.destination, link.slug, link.domain)
                .join(dom, dom.host == link.domain)
                .where(
                    link.provider == LinkProviderKey.SELF,
                    link.domain == host,
                    link.slug == slug,
                    link.status == LinkStatus.ACTIVE,
                    dom.status == DomainStatus.ACTIVE,
                    or_(dom.owner_id.is_(None), dom.owner_id == link.user_id),
                )
                .order_by(link.id)
                .limit(1),
            ).first()
            if row is None:
                return None
            return BridgeTarget(
                id=row.id,
                destination=row.destination,
                slug=row.slug,
                domain=row.domain,
            )

    def provider_links(
        self,
        user_id: int,
        provider: str,
        statuses: tuple[LinkStatus, ...],
    ) -> list[SelfLink]:
        link = ShortLinkRow
        with session_scope() as s:
            rows = s.execute(
                select(link).where(
                    link.user_id == user_id,
                    link.provider == provider,
                    link.status.in_(statuses),
                ),
            ).scalars()
            return [
                SelfLink(
                    remote_id=r.remote_id,
                    slug=r.slug,
                    domain=r.domain,
                    url=r.url,
                    destination=r.destination,
                    active=r.status == LinkStatus.ACTIVE,
                    adult=r.adult,
                    created_at=r.created_at.timestamp(),
                    id=r.id,
                )
                for r in rows
            ]

    def taken(self, user_id: int, provider: str) -> list[LinkAddress]:
        with session_scope() as s:
            rows = s.execute(
                select(ShortLinkRow.domain, ShortLinkRow.slug).where(
                    ShortLinkRow.user_id == user_id,
                    ShortLinkRow.provider == provider,
                ),
            ).all()
            link_address_list: list[LinkAddress] = []
            for d, slug in rows:
                link_address_list.append(LinkAddress(domain=d, slug=slug))
            return link_address_list

    def slugs_on_domain(self, provider: str, domain: str) -> list[str]:
        with session_scope() as s:
            return list(
                s.execute(
                    select(ShortLinkRow.slug).where(
                        ShortLinkRow.provider == provider,
                        ShortLinkRow.domain == domain,
                    ),
                ).scalars(),
            )

    def add_creating(
        self,
        user_id: int,
        provider: str,
        links: list[PlannedLink],
    ) -> list[int]:
        with session_scope() as s:
            ids = []
            for link in links:
                creator_id = _creator_of_account(s, link.account_id)
                if creator_id is None and link.creator:
                    creator_id = s.execute(
                        select(CreatorRow.id).where(
                            CreatorRow.user_id == user_id,
                            CreatorRow.name == link.creator,
                        ),
                    ).scalar_one_or_none()
                row = ShortLinkRow(
                    user_id=user_id,
                    provider=provider,
                    slug=link.slug,
                    domain=link.domain,
                    url="",
                    destination=link.destination,
                    target=link.target,
                    account_id=link.account_id,
                    creator_id=creator_id,
                    status=LinkStatus.CREATING,
                )
                s.add(row)
                try:
                    s.flush()
                except IntegrityError as exc:
                    _taken(exc)
                    raise
                ids.append(row.id)
            return ids

    def created(self, link_id: int, remote: RemoteLink) -> None:
        with session_scope() as s:
            s.execute(
                update(ShortLinkRow)
                .where(ShortLinkRow.id == link_id)
                .values(CreatedLink.model_validate(remote).model_dump())
                .values(
                    status=LinkStatus.ACTIVE if remote.active else LinkStatus.INACTIVE,
                    error=None,
                ),
            )

    def set_status(
        self,
        ids: list[int],
        status: LinkStatus,
        error: str | None = None,
    ) -> None:
        with session_scope() as s:
            s.execute(
                update(ShortLinkRow)
                .where(ShortLinkRow.id.in_(ids))
                .values(status=status, error=error),
            )

    def set_slug(self, link_id: int, slug: str) -> None:
        with session_scope() as s:
            s.execute(
                update(ShortLinkRow)
                .where(ShortLinkRow.id == link_id)
                .values(slug=slug),
            )

    def set_destination(
        self,
        link_id: int,
        owner: int,
        destination: str,
        target: str | None,
    ) -> None:
        with session_scope() as s:
            s.execute(
                update(ShortLinkRow)
                .where(ShortLinkRow.id == link_id, ShortLinkRow.user_id == owner)
                .values(destination=destination, target=target, error=None),
            )

    def set_adult(self, ids: list[int]) -> None:
        with session_scope() as s:
            s.execute(
                update(ShortLinkRow)
                .where(ShortLinkRow.id.in_(ids))
                .values(adult=True, error=None),
            )

    def set_creator(
        self,
        ids: list[int],
        creator: str | None,
        owner: int | None = None,
    ) -> int:
        link = ShortLinkRow
        with session_scope() as s:
            rows = s.execute(
                select(link.id, link.user_id).where(
                    link.id.in_(ids),
                    *mine(link.user_id, owner),
                ),
            ).all()
            for link_id, user_id in rows:
                creator_id = None
                if creator:
                    creator_id = s.execute(
                        select(CreatorRow.id).where(
                            CreatorRow.user_id == user_id,
                            CreatorRow.name == creator,
                        ),
                    ).scalar_one_or_none()
                s.execute(
                    update(link)
                    .where(link.id == link_id)
                    .values(creator_id=creator_id),
                )
            return len(rows)

    def remove(self, ids: list[int]) -> None:
        with session_scope() as s:
            s.execute(delete(ShortLinkRow).where(ShortLinkRow.id.in_(ids)))

    def record_sync(  # noqa: C901, PLR0913, PLR0917
        self,
        user_id: int,
        provider: str,
        remotes: list[dict[str, Any]],
        days: dict[str, list[dict[str, Any]]],
        accounts: dict[str, int],
        create_ttl_s: float,
        *,
        drop_unlisted: bool,
    ) -> None:
        cutoff = datetime.now(UTC) - timedelta(seconds=create_ttl_s)
        link = ShortLinkRow
        with session_scope() as s:
            rows = list(
                s.execute(
                    select(link).where(
                        link.user_id == user_id,
                        link.provider == provider,
                    ),
                ).scalars(),
            )
            by_remote = {}
            for each_r in rows:
                if each_r.remote_id:
                    by_remote[each_r.remote_id] = each_r
            by_address = {}
            for each_r_2 in rows:
                by_address[(each_r_2.domain, each_r_2.slug)] = each_r_2
            seen: set[int] = set()
            kept: list[tuple[ShortLinkRow, list[dict[str, Any]]]] = []
            for remote in remotes:
                row = by_remote.get(remote["remote_id"]) or by_address.get(
                    (remote["domain"], remote["slug"]),
                )
                if row is None:
                    account_id = accounts.get(remote["slug"])
                    made = remote["created_at"]
                    row = ShortLinkRow(
                        user_id=user_id,
                        provider=provider,
                        slug=remote["slug"],
                        domain=remote["domain"],
                        destination=remote["destination"],
                        target=remote["target"],
                        account_id=account_id,
                        creator_id=_creator_of_account(s, account_id),
                        **(
                            {"created_at": datetime.fromtimestamp(made, UTC)}
                            if made
                            else {}
                        ),
                    )
                    s.add(row)
                elif row.status == LinkStatus.DELETING:
                    seen.add(row.id)
                    if row.updated_at >= cutoff:
                        continue
                    row.error = "Delete interrupted: delete it again"
                row.remote_id = remote["remote_id"]
                row.slug, row.domain = remote["slug"], remote["domain"]
                row.url, row.destination = remote["url"], remote["destination"]
                row.target = row.target or remote["target"]
                row.status = (
                    LinkStatus.ACTIVE if remote["active"] else LinkStatus.INACTIVE
                )
                if remote["adult"] is not None:
                    row.adult = remote["adult"]
                if row.error != "Delete interrupted: delete it again":
                    row.error = None
                kept.append((row, days.get(remote["remote_id"], [])))
            s.flush()
            seen.update(row.id for row, _ in kept)
            mapping = {}
            for each_row, link_days in kept:
                mapping[each_row.id] = link_days
            self._replace_days(s, mapping)
            self._settle_unlisted(
                s,
                rows,
                seen,
                cutoff,
                drop_unlisted=drop_unlisted,
            )

    def _settle_unlisted(
        self,
        session: Session,
        rows: list[ShortLinkRow],
        seen: set[int],
        cutoff: datetime,
        *,
        drop_unlisted: bool,
    ) -> None:
        for row in rows:
            if row.id in seen:
                continue
            if row.status in (*LIVE, LinkStatus.DELETING):
                if drop_unlisted:
                    session.delete(row)
            elif row.status == LinkStatus.CREATING and row.created_at < cutoff:
                row.status = LinkStatus.FAILED
                row.error = "Interrupted while being made: remove it and generate again"

    @staticmethod
    def _replace_days(s: Session, days_of: dict[int, list[dict[str, Any]]]) -> None:
        mapping = {}
        for each_link_id, each_days in days_of.items():
            if each_days:
                mapping[each_link_id] = each_days
        days_of = mapping
        if not days_of:
            return
        s.execute(
            delete(ShortLinkDayRow).where(
                or_(
                    *(
                        and_(
                            ShortLinkDayRow.link_id == link_id,
                            ShortLinkDayRow.day
                            >= min(date.fromisoformat(d["day"]) for d in days),
                        )
                        for link_id, days in days_of.items()
                    ),
                ),
            ),
        )
        items = []
        for each_link_id_2, each_days_2 in days_of.items():
            for day in each_days_2:
                items.append(
                    {
                        "link_id": each_link_id_2,
                        "day": date.fromisoformat(day["day"]),
                        "views": day["views"],
                        "clicks": day["clicks"],
                    },
                )
        s.execute(
            insert(ShortLinkDayRow),
            items,
        )

    @cached
    def syncs(self, owner: int | None = None) -> list[LinkSync]:
        with session_scope() as s:
            return records_from_rows(
                LinkSync,
                s.scalars(
                    select(LinkSyncRow).where(*mine(LinkSyncRow.user_id, owner)),
                ).all(),
            )

    @invalidates_cache
    def claim_due(
        self,
        pairs: list[LinkSyncKey],
        interval_s: float,
        claim_ttl_s: float,
    ) -> list[LinkSyncKey]:
        if not pairs:
            return []
        now = time.time()
        sync = LinkSyncRow
        with session_scope() as s:
            items = []
            for pair in pairs:
                items.append({"user_id": pair.user_id, "provider": pair.provider})
            s.execute(
                insert(sync).values(items).on_conflict_do_nothing(),
            )
            claimed = s.execute(
                update(sync)
                .where(
                    or_(
                        *(
                            (sync.user_id == k.user_id) & (sync.provider == k.provider)
                            for k in pairs
                        ),
                    ),
                    or_(sync.synced_at.is_(None), sync.synced_at < now - interval_s),
                    or_(sync.claimed_at.is_(None), sync.claimed_at < now - claim_ttl_s),
                )
                .values(claimed_at=now)
                .returning(sync.user_id, sync.provider),
            ).all()
            link_sync_keys: list[LinkSyncKey] = []
            for u, p in sorted((u, p) for u, p in claimed):
                link_sync_keys.append(LinkSyncKey(user_id=u, provider=p))
            return link_sync_keys

    @invalidates_cache
    def mark_due(self, user_id: int, provider: str | None = None) -> None:
        sync = LinkSyncRow
        with session_scope() as s:
            s.execute(
                update(sync)
                .where(
                    sync.user_id == user_id,
                    *([sync.provider == provider] if provider else []),
                )
                .values(synced_at=None, claimed_at=None),
            )

    @invalidates_cache
    def synced(self, user_id: int, provider: str, usage: Usage | None) -> None:
        synced_at = time.time()
        stored_usage = null() if usage is None else usage
        added = insert(LinkSyncRow).values(
            user_id=user_id,
            provider=provider,
            synced_at=synced_at,
            claimed_at=None,
            error=None,
            usage=stored_usage,
        )
        with session_scope() as s:
            s.execute(
                added.on_conflict_do_update(
                    index_elements=["user_id", "provider"],
                    set_={
                        "synced_at": synced_at,
                        "claimed_at": None,
                        "error": None,
                        "usage": func.coalesce(added.excluded.usage, LinkSyncRow.usage),
                    },
                ),
            )

    @invalidates_cache
    def sync_failed(self, user_id: int, provider: str, error: str) -> None:
        synced_at = time.time()
        with session_scope() as s:
            s.execute(
                insert(LinkSyncRow)
                .values(
                    user_id=user_id,
                    provider=provider,
                    synced_at=synced_at,
                    claimed_at=None,
                    error=error,
                )
                .on_conflict_do_update(
                    index_elements=["user_id", "provider"],
                    set_={"synced_at": synced_at, "claimed_at": None, "error": error},
                ),
            )
