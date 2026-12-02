# Copyright (C) 2026 jpkrajewski

from typing import override
from urllib.parse import urlencode

from pydantic import BaseModel, SecretStr

from ofmhelpers.config import settings
from ofmhelpers.db.users.schema import Identity
from ofmhelpers.integrations.signin.base import (
    CodeGrant,
    Provider,
    TokenReply,
    checked,
    claims,
    token_request,
)
from ofmhelpers.integrations.signin.constants import signin_constants
from ofmhelpers.integrations.signin.errors import SignInError
from ofmhelpers.integrations.storage.gdrive.client import SCOPES as DRIVE_SCOPES
from ofmhelpers.integrations.storage.gdrive.constants import gdrive_constants

__all__ = ["DRIVE_SCOPES"]


class _OAuthClient(BaseModel):
    client_id: str
    client_secret: str


def _client() -> _OAuthClient:
    signin = settings.signin
    if not signin.google_configured or signin.google_client_secret is None:
        msg = "Sign in with Google is not set up"
        raise SignInError(msg)
    return _OAuthClient(
        client_id=signin.google_client_id,
        client_secret=signin.google_client_secret.get_secret_value(),
    )


class Google(Provider):
    name = "google"
    label = "Google"
    callback_method = "GET"
    local_consent = False
    linkable = True
    connects_drive = True

    @override
    def configured(self) -> bool:
        return settings.signin.google_configured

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
        client_id = _client().client_id
        query = {
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": " ".join(
                (*signin_constants().sign_in_scopes, *DRIVE_SCOPES)
                if connect
                else signin_constants().sign_in_scopes,
            ),
            "state": state,
            "nonce": nonce,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        }
        if connect:
            query |= {
                "access_type": "offline",
                "include_granted_scopes": "true",
                "prompt": "consent",
            }
        else:
            query["prompt"] = "select_account"
        return f"{signin_constants().auth_url}?{urlencode(query)}"

    @override
    def exchange(self, code: str, redirect_uri: str, verifier: str) -> TokenReply:
        oauth = _client()
        grant = CodeGrant(
            code=code,
            client_id=oauth.client_id,
            client_secret=oauth.client_secret,
            redirect_uri=redirect_uri,
            code_verifier=verifier or None,
        )
        return token_request(
            gdrive_constants().google_oauth_endpoint,
            grant,
            self.label,
        )

    @override
    def identity(self, reply: TokenReply, nonce: str) -> Identity:
        found = checked(
            claims(reply.id_token),
            nonce,
            issuers=signin_constants().google_issuers,
            audience=_client().client_id,
        )
        return Identity(
            provider=self.name,
            subject=found.sub,
            email=found.email,
            email_verified=found.email_verified,
            name=found.name,
            refresh_token=SecretStr(reply.refresh_token)
            if reply.refresh_token
            else None,
        )
