# Copyright (C) 2026 jpkrajewski

import logging
from http import HTTPStatus

from pydantic import ValidationError

from ofmhelpers.config import settings
from ofmhelpers.integrations import outbound
from ofmhelpers.integrations.snapchat.constants import snapchat_constants
from ofmhelpers.integrations.snapchat.errors import (
    SnapchatError,
    SnapchatNotFoundError,
    SnapchatNotPublicError,
    SnapchatRateLimitedError,
    SnapchatUnavailableError,
)
from ofmhelpers.integrations.snapchat.schema import (
    NextData,
    ProfileProps,
    PublicProfile,
    SnapchatProfile,
    SpotlightPost,
)

logger = logging.getLogger(__name__)


def profile_props(html: str) -> ProfileProps:
    found = snapchat_constants().next_data.search(html)
    if found is None:
        msg = "Snapchat changed its profile page (no page data)"
        raise SnapchatError(msg)
    try:
        return NextData.model_validate_json(found.group(1)).props.page
    except ValidationError as exc:
        msg = "Snapchat changed its profile page (unreadable page data)"
        raise SnapchatError(msg) from exc


def _posts(username: str, props: ProfileProps) -> list[SpotlightPost]:
    if len(props.highlights) != len(props.spotlights):
        msg = "Snapchat changed its profile page (Spotlight lists differ)"
        raise SnapchatError(msg)
    spotlight_posts: list[SpotlightPost] = []
    for h, s in zip(props.highlights, props.spotlights, strict=False):
        if h.story_id and h.story_id.value and s.video.uploaded_ms > 0:
            spotlight_posts.append(
                SpotlightPost(
                    id=h.story_id.value,
                    url=f"{snapchat_constants().root}/@{username}/spotlight/{h.story_id.value}",
                    views=s.views,
                    posted_at=s.video.uploaded_ms / 1000,
                    thumbnail_url=s.video.thumbnail_url,
                ),
            )
    return spotlight_posts


class SnapchatClient:
    def __init__(self, proxy: str | None = None) -> None:
        self._session = outbound.page_session(settings.snapchat, proxy)

    def profile(self, username: str) -> SnapchatProfile:
        _session = self._session.get(
            f"{snapchat_constants().root}/@{username}",
            timeout=settings.snapchat.timeout_s,
        )
        if _session.status_code == HTTPStatus.NOT_FOUND:
            msg = f"@{username} is not on Snapchat"
            raise SnapchatNotFoundError(msg)
        if _session.status_code == HTTPStatus.TOO_MANY_REQUESTS:
            msg = "Snapchat asked to slow down"
            raise SnapchatRateLimitedError(msg)
        if _session.status_code >= HTTPStatus.BAD_REQUEST:
            msg = f"Snapchat answered {_session.status_code}"
            raise SnapchatUnavailableError(msg)
        props = profile_props(_session.text)
        if not props.user.case:
            msg = f"@{username} is not on Snapchat"
            raise SnapchatNotFoundError(msg)
        public = props.user.public
        if public is None:
            msg = f"@{username} is not a public profile: Snapchat shows no numbers"
            raise SnapchatNotPublicError(msg)
        return self._profile(public, props)

    @staticmethod
    def _profile(public: PublicProfile, props: ProfileProps) -> SnapchatProfile:
        username = public.username.lower()
        posts = _posts(username, props)
        return SnapchatProfile(
            username=username,
            user_id=public.user_id,
            display_name=public.title,
            subscribers=public.subscribers or None,
            avatar_url=public.avatar_url,
            posts=posts,
            hidden_posts=len(props.highlights) - len(posts),
            complete=not props.cursor,
        )
