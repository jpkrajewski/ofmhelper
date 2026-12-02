# Copyright (C) 2026 jpkrajewski

import json
import logging
from http import HTTPStatus
lazy import re

from pydantic import ValidationError

from ofmhelpers.config import settings
from ofmhelpers.integrations import outbound
from ofmhelpers.integrations.x.constants import x_constants
from ofmhelpers.integrations.x.errors import (
    XError,
    XNotFoundError,
    XRateLimitedError,
    XUnavailableError,
)
from ofmhelpers.integrations.x.schema import (
    Answer,
    PostResult,
    UserResult,
    XPost,
    XProfile,
)

logger = logging.getLogger(__name__)
_JSON_ESCAPES = frozenset('"\\/bfnrtu')
_JS_ONLY_ESCAPES = frozendict({"v": "\\u000b", "0": "\\u0000", "\n": ""})


def _json_escape(found: re.Match[str]) -> str:
    hex_code, char = found.group(1), found.group(2)
    if hex_code is not None:
        return f"\\u00{hex_code}"
    if char in _JSON_ESCAPES:
        return f"\\{char}"
    return _JS_ONLY_ESCAPES.get(char, char)


def _decoded(js_string: str) -> str:
    text: str = json.loads(
        f'"{x_constants().js_escape.sub(_json_escape, js_string)}"',
        strict=False,
    )
    return text


def embedded_answers(html: str) -> list[Answer]:
    found: list[Answer] = []
    for match in x_constants().answer.finditer(html):
        try:
            found.append(Answer.model_validate_json(_decoded(match.group(1))))
        except ValueError, ValidationError:
            logger.warning("x: an embedded answer could not be read", exc_info=True)
    return found


def _user(answers: list[Answer]) -> UserResult | None:
    return next(
        (
            a.data.user.result
            for a in answers
            if a.data.user and a.data.user.result and a.data.user.result.counts
        ),
        None,
    )


def _originals(answers: list[Answer]) -> list[PostResult]:
    return next(
        (
            a.data.user.result.posts()
            for a in answers
            if a.data.user and a.data.user.result and a.data.user.result.originals
        ),
        [],
    )


def _post(username: str, post: PostResult) -> XPost:
    return XPost(
        id=post.rest_id,
        url=f"{x_constants().root}/{username}/status/{post.rest_id}",
        views=post.views.count,
        posted_at=post.posted_ms / 1000,
        thumbnail_url=next((m.media_url_https for m in post.media), ""),
    )


class XClient:
    def __init__(self, proxy: str | None = None) -> None:
        self._session = outbound.page_session(settings.x, proxy)

    def profile(self, username: str) -> XProfile:
        _session = self._session.get(
            f"{x_constants().root}/{username}",
            timeout=settings.x.timeout_s,
        )
        if _session.status_code == HTTPStatus.NOT_FOUND:
            msg = f"@{username} is not on X"
            raise XNotFoundError(msg)
        if _session.status_code == HTTPStatus.TOO_MANY_REQUESTS:
            msg = "X asked to slow down"
            raise XRateLimitedError(msg)
        if _session.status_code >= HTTPStatus.BAD_REQUEST:
            msg = f"X answered {_session.status_code}"
            raise XUnavailableError(msg)
        answers = embedded_answers(_session.text)
        user = _user(answers)
        if user is None or user.core is None or user.counts is None:
            msg = (
                f"X shows no profile for @{username} (suspended, or X changed its page)"
            )
            raise XError(msg)
        name = user.core.screen_name.lower()
        posts = []
        for original in _originals(answers):
            posts.append(_post(name, original))
        return XProfile(
            username=name,
            user_id=user.rest_id,
            name=user.core.name,
            followers=user.counts.followers,
            following=user.counts.following,
            is_protected=user.privacy.protected,
            is_verified=user.verification.is_blue_verified,
            avatar_url=user.avatar.image_url.replace(
                x_constants().small_avatar,
                x_constants().big_avatar,
            ),
            posts=posts,
            complete=False,
        )
