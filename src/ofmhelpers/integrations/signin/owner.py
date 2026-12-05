# Copyright (C) 2026 jpkrajewski

import hmac
from typing import override

from itsdangerous import BadSignature, URLSafeTimedSerializer

from ofmhelpers.config import settings
from ofmhelpers.db.users.schema import Identity
from ofmhelpers.integrations.signin.base import Provider, TokenReply
from ofmhelpers.integrations.signin.constants import signin_constants
from ofmhelpers.integrations.signin.errors import SignInError


def _codes() -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(
        settings.session.session_secret,
        salt="ofm-owner-sign-in",
    )


def password_ok(password: str) -> bool:
    admin = settings.web.app_password_admin
    return bool(admin) and hmac.compare_digest(
        password.encode(),
        (admin or "").encode(),
    )


def owner_code(nonce: str) -> str:
    return _codes().dumps(nonce)


class Owner(Provider):
    label = "Big G Login"
    callback_method = "GET"
    local_consent = True
    linkable = False
    connects_drive = False

    @property
    @override
    def name(self) -> str:
        return settings.signin.owner_provider

    @override
    def configured(self) -> bool:
        return bool(settings.web.app_password_admin)

    @override
    def consent_url(
        self,
        redirect_uri: str,
        state: str,
        nonce: str,
        *,
        connect: bool,
        challenge: str,
    ) -> str:
        return f"/auth/owner/consent?state={state}"

    @override
    def exchange(
        self,
        code: str,
        redirect_uri: str,
        verifier: str,
    ) -> TokenReply:
        try:
            nonce = _codes().loads(code, max_age=signin_constants().code_ttl_s)
        except BadSignature as exc:
            msg = "This sign-in took too long: try again"
            raise SignInError(msg) from exc
        return TokenReply(id_token=nonce)

    @override
    def identity(self, reply: TokenReply, nonce: str) -> Identity:
        if not hmac.compare_digest(reply.id_token, nonce):
            msg = "This sign-in was not started here: try again"
            raise SignInError(msg)
        return Identity(
            provider=self.name,
            subject=signin_constants().subject,
            name=self.label,
        )
