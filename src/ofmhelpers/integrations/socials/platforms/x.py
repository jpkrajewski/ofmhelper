# Copyright (C) 2026 jpkrajewski

import time
from typing import override

from ofmhelpers.config import settings
from ofmhelpers.db.tracked_accounts.models import XNames
from ofmhelpers.integrations.socials.errors import ClientErrors
from ofmhelpers.integrations.socials.models import (
    AccountProfile,
    AccountStats,
    PostStat,
)
from ofmhelpers.integrations.socials.platforms.base import Platform
from ofmhelpers.integrations.socials.platforms.x_apify import ApifyXSource
from ofmhelpers.integrations.x import (
    XClient,
    XError,
    XNotFoundError,
    XProfile,
    XRateLimitedError,
    XUnavailableError,
)
lazy from ofmhelpers.integrations.socials.sources import AccountSource

_ERRORS = ClientErrors(
    rate_limited=XRateLimitedError,
    retryable=(XUnavailableError, XNotFoundError),
    lasting=XError,
)


def _stats(found: XProfile) -> AccountStats:
    posts = []
    for post in found.posts:
        posts.append(PostStat.model_validate(post, from_attributes=True))
    return AccountStats(
        profile=AccountProfile(
            handle=found.username,
            account_id=found.user_id,
            display_name=found.name,
            followers=found.followers,
            following=found.following,
            is_private=found.is_protected,
            is_verified=found.is_verified,
            avatar_url=found.avatar_url,
        ),
        posts=posts,
        complete=found.complete and not found.is_protected,
        scanned_at=time.time(),
    )


class XPlatform(XNames, Platform):
    reads_logged_in = False

    @override
    def proxies(self) -> list[str]:
        return settings.x.proxy_urls

    @override
    def api_source(self) -> AccountSource:
        return ApifyXSource()

    @override
    def fetch(
        self,
        handle: str,
        proxy: str | None,
        cookies: str | None = None,
    ) -> AccountStats:
        with _ERRORS.mapped():
            return _stats(XClient(proxy).profile(handle))
