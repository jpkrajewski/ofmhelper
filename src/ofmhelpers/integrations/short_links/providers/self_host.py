# Copyright (C) 2026 jpkrajewski

import time
from typing import override
lazy from datetime import date

from ofmhelpers.config import settings
from ofmhelpers.db.self_links import store
from ofmhelpers.db.short_links.catalog.schema import RemoteListing
from ofmhelpers.db.short_links.constants import LinkProviderKey
from ofmhelpers.integrations.short_links import RemoteLink, Usage
from ofmhelpers.integrations.short_links.providers.base import (
    LocalKeyProvider,
    RequestHeaders,
)
lazy from ofmhelpers.integrations.short_links import LinkDays, LinkHours, NewLink


class SelfProvider(LocalKeyProvider):
    key = LinkProviderKey.SELF

    def __init__(self, api_key: str) -> None:
        self.api_key = api_key
        self.user_id = int(api_key)

    @classmethod
    @override
    def local_key(cls, user_id: int) -> str | None:
        return str(user_id)

    @override
    def _headers(self) -> RequestHeaders:
        return RequestHeaders()

    @override
    def create(self, link: NewLink) -> RemoteLink:
        return RemoteLink(
            remote_id=f"{link.domain}/{link.slug}",
            slug=link.slug,
            domain=link.domain,
            url=f"https://{link.domain}/{link.slug}",
            destination=link.destination,
            active=True,
            adult=True,
            created_at=time.time(),
        )

    @override
    def list_links(self) -> RemoteListing:
        return RemoteListing(links=store.live_links(self.user_id))

    @override
    def daily(self, remote_ids: list[str], start: date, end: date) -> list[LinkDays]:
        return store.daily(self.user_id, remote_ids, start, end)

    @override
    def hourly(self, remote_ids: list[str], day: date) -> list[LinkHours]:
        return store.hourly(self.user_id, remote_ids, day)

    @override
    def enable_adult(self, remote_id: str) -> None: ...

    @override
    def set_destination(self, remote_id: str, destination: str) -> None: ...

    @override
    def delete(self, remote_id: str) -> None: ...

    @override
    def usage(self) -> Usage:
        return Usage(
            used=store.live_count(self.user_id),
            limit=settings.links.self_link_limit,
        )
