# Copyright (C) 2026 jpkrajewski

import logging
from urllib.parse import urlencode

lazy from fastapi import Request

from ofmhelpers.cache.rate_limit import (
    clear_failed_logins,
    clear_failed_user_logins,
    client_id,
    login_blocked,
    record_failed_login,
    record_failed_user_login,
    user_login_blocked,
)
from ofmhelpers.config import settings
from ofmhelpers.features.signin.constants import signin_constants
from ofmhelpers.features.signin.outcome import Outcome, signed_in
from ofmhelpers.features.signin.state import unseal
from ofmhelpers.features.users import credentials
from ofmhelpers.features.users.errors import PasswordRejectedError, WrongPasswordError
from ofmhelpers.integrations.signin import SignInError
from ofmhelpers.integrations.signin.owner import owner_code, password_ok

logger = logging.getLogger(__name__)


def login(request: Request, email: str | None, password: str, next_url: str) -> Outcome:
    if login_blocked(request):
        logger.warning("login rate limit hit from %s", client_id(request))
        return Outcome(
            next_url=next_url,
            error=signin_constants().too_many,
            status_code=429,
        )
    if email is None:
        email = settings.signin.password_admin
    user = credentials.password_sign_in(email, password)
    if user is None:
        record_failed_login(request)
        logger.warning(
            "failed login attempt for %r from %s",
            email.strip()[:320],
            client_id(request),
        )
        return Outcome(
            next_url=next_url,
            error="Wrong email or password",
            status_code=401,
        )
    clear_failed_logins(request)
    return signed_in(user, next_url, "password")


def change_password(user_id: int, current: str, password: str, confirm: str) -> None:
    if user_login_blocked(user_id):
        logger.warning("password change rate limit hit for user %s", user_id)
        raise PasswordRejectedError(signin_constants().too_many)
    try:
        credentials.change_password(user_id, current, password, confirm)
    except WrongPasswordError:
        record_failed_user_login(user_id)
        logger.warning("wrong current password for user %s", user_id)
        raise
    clear_failed_user_logins(user_id)


def va_login(request: Request, employer: str, password: str, next_url: str) -> Outcome:
    if login_blocked(request):
        logger.warning("login rate limit hit from %s", client_id(request))
        return Outcome(
            next_url=next_url,
            error=signin_constants().too_many,
            status_code=429,
        )
    user = credentials.va_sign_in(employer, password)
    if user is None:
        record_failed_login(request)
        logger.warning(
            "failed VA login for employer %r from %s",
            employer.strip()[:320],
            client_id(request),
        )
        return Outcome(
            next_url=next_url,
            error="Wrong employer email or password",
            status_code=401,
        )
    clear_failed_logins(request)
    return signed_in(user, next_url, "va")


def owner_consent(request: Request, state: str, password: str) -> Outcome:
    if login_blocked(request):
        logger.warning("login rate limit hit from %s", client_id(request))
        return Outcome(error=signin_constants().too_many, status_code=429)
    try:
        carried = unseal(
            request.cookies.get(signin_constants().state_cookie, ""),
            "owner",
            state,
        )
    except SignInError as exc:  # silent: shown on the page
        return Outcome(error=str(exc), status_code=400)
    if not password_ok(password):
        record_failed_login(request)
        logger.warning("failed app owner sign-in from %s", client_id(request))
        return Outcome(error="Wrong admin password", status_code=401)
    clear_failed_logins(request)
    query = urlencode({"code": owner_code(carried.nonce), "state": state})
    return Outcome(redirect=f"/auth/owner/callback?{query}")
