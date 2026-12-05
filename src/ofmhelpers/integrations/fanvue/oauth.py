# Copyright (C) 2026 jpkrajewski

import logging
import time
from http import HTTPStatus
from urllib.parse import urlencode

import requests
from pydantic import SecretStr, ValidationError

from ofmhelpers.config import settings
from ofmhelpers.db.chats.schema import ChatTokens
from ofmhelpers.integrations import outbound
from ofmhelpers.integrations.fanvue.errors import FanvueError
from ofmhelpers.integrations.fanvue.models import (
    CodeGrant,
    OAuthRefusal,
    RefreshGrant,
    TokenReply,
)

logger = logging.getLogger(__name__)


def authorize_url(redirect_uri: str, state: str, challenge: str) -> str:
    query = urlencode(
        {
            "client_id": settings.fanvue.client_id,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": settings.fanvue.scopes,
            "state": state,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        },
    )
    return f"{settings.fanvue.authorize_url}?{query}"


def _token_call(grant: CodeGrant | RefreshGrant) -> requests.Response:
    session = outbound.mount(requests.Session())
    return session.post(
        settings.fanvue.token_url,
        data=grant.model_dump(),
        auth=(settings.fanvue.client_id, settings.fanvue.client_secret),
        timeout=settings.fanvue.timeout_s,
    )


def _tokens(r: requests.Response) -> ChatTokens:
    if not r.ok:
        logger.warning("fanvue token call answered %s", r.status_code)
        msg = f"Fanvue token error {r.status_code}"
        raise FanvueError(msg)
    try:
        reply = TokenReply.model_validate(r.json())
    except ValueError, ValidationError:
        msg = "Fanvue answered an unexpected token reply"
        raise FanvueError(msg) from None
    return ChatTokens(
        access_token=SecretStr(reply.access_token),
        refresh_token=SecretStr(reply.refresh_token),
        expires_at=time.time() + reply.expires_in,
    )


def exchange(code: str, redirect_uri: str, verifier: str) -> ChatTokens:
    grant = CodeGrant(code=code, redirect_uri=redirect_uri, code_verifier=verifier)
    try:
        return _tokens(_token_call(grant))
    except requests.RequestException as e:
        msg = "Fanvue is not answering"
        raise FanvueError(msg) from e


def _refresh_call(refresh_token: str) -> requests.Response:
    tries = settings.fanvue.refresh_tries
    for attempt in range(1, tries + 1):
        try:
            answer = _token_call(RefreshGrant(refresh_token=refresh_token))
        except requests.RequestException as e:
            if attempt == tries:
                msg = "Fanvue is not answering"
                raise FanvueError(msg) from e
            continue
        if answer.status_code < HTTPStatus.INTERNAL_SERVER_ERROR or attempt == tries:
            return answer
    msg = "Fanvue is not answering"
    raise FanvueError(msg)


def refresh(refresh_token: str) -> ChatTokens | None:
    answer = _refresh_call(refresh_token)
    refusal = _refusal(answer)
    if refusal.error == "invalid_grant":
        logger.warning(
            "fanvue refused a refresh token: invalid_grant: %s",
            refusal.error_description,
        )
        return None
    return _tokens(answer)


def _refusal(answer: requests.Response) -> OAuthRefusal:
    if answer.status_code != HTTPStatus.BAD_REQUEST:
        return OAuthRefusal()
    try:
        return OAuthRefusal.model_validate_json(answer.content)
    except ValidationError:  # silent: not JSON: no field
        return OAuthRefusal()
