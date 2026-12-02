# Copyright (C) 2026 jpkrajewski

import base64
import json
import time
from abc import ABC, abstractmethod

import requests
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from ofmhelpers.integrations import outbound
from ofmhelpers.integrations.signin.constants import signin_constants
from ofmhelpers.integrations.signin.errors import SignInError
lazy from ofmhelpers.db.users.schema import Identity


class Claims(BaseModel):
    sub: str
    email: str = ""
    email_verified: bool = False
    name: str = ""
    nonce: str = ""
    iss: str = ""
    aud: str | list[str] = ""
    exp: float = 0

    @field_validator("email", mode="after")
    @classmethod
    def _lower(cls, value: str) -> str:
        return value.strip().lower()


class TokenReply(BaseModel):
    id_token: str
    refresh_token: str | None = None


class CodeGrant(BaseModel):
    model_config = ConfigDict(frozen=True)

    grant_type: str = "authorization_code"
    code: str
    client_id: str
    client_secret: str = Field(repr=False)
    redirect_uri: str
    code_verifier: str | None = None


class Provider(ABC):
    @property
    @abstractmethod
    def name(self) -> str: ...

    label: str
    callback_method: str
    local_consent: bool
    linkable: bool
    connects_drive: bool

    @abstractmethod
    def configured(self) -> bool: ...

    @abstractmethod
    def consent_url(
        self,
        redirect_uri: str,
        state: str,
        nonce: str,
        *,
        connect: bool,
        challenge: str,
    ) -> str: ...

    @abstractmethod
    def exchange(self, code: str, redirect_uri: str, verifier: str) -> TokenReply: ...

    @abstractmethod
    def identity(self, reply: TokenReply, nonce: str) -> Identity: ...


def claims(id_token: str) -> Claims:
    try:
        payload = id_token.split(".")[1]
        raw = base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4))
        return Claims.model_validate(json.loads(raw))
    except (IndexError, ValueError, ValidationError) as exc:
        msg = "The sign-in answer could not be read"
        raise SignInError(msg) from exc


def checked(
    found: Claims,
    nonce: str,
    *,
    issuers: tuple[str, ...],
    audience: str,
    now: float | None = None,
) -> Claims:
    audiences = [found.aud] if isinstance(found.aud, str) else found.aud
    current = time.time() if now is None else now
    if (
        not nonce
        or found.nonce != nonce
        or found.iss not in issuers
        or audience not in audiences
        or found.exp <= current
    ):
        msg = "The sign-in answer did not match this sign-in: try again"
        raise SignInError(msg)
    return found


def token_request(url: str, grant: CodeGrant, what: str) -> TokenReply:
    try:
        response = outbound.post(
            url,
            data=grant.model_dump(exclude_none=True),
            timeout=signin_constants().timeout_s,
        )
    except requests.RequestException as exc:
        msg = f"{what} sign-in failed: {exc}"
        raise SignInError(msg) from exc
    if not response.ok:
        msg = f"{what} refused the sign-in ({response.status_code})"
        raise SignInError(msg)
    try:
        return TokenReply.model_validate(response.json())
    except (ValueError, ValidationError) as exc:
        msg = f"{what} answered the sign-in with something unreadable"
        raise SignInError(msg) from exc
