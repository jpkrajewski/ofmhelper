# Copyright (C) 2026 jpkrajewski

from typing import Any, NoReturn
lazy from collections.abc import Callable, Mapping

import requests
from pydantic import BaseModel, ConfigDict
from urllib3.exceptions import MaxRetryError, NewConnectionError

from ofmhelpers.integrations import outbound
from ofmhelpers.integrations.ai_providers.constants import ai_providers_constants
from ofmhelpers.integrations.ai_providers.errors import ProviderUnavailableError


class Lenient(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)


def bearer_session(api_key: str) -> requests.Session:
    session = outbound.mount(requests.Session())
    session.headers["Authorization"] = f"Bearer {api_key}"
    return session


def _never_sent(exc: requests.RequestException) -> bool:
    if isinstance(exc, requests.ConnectTimeout):
        return True
    cause = exc.args[0] if exc.args else None
    return isinstance(exc, requests.ConnectionError) and isinstance(
        cause.reason if isinstance(cause, MaxRetryError) else cause,
        NewConnectionError,
    )


def call(  # noqa: PLR0913
    session: requests.Session,
    label: str,
    refused: Callable[[requests.Response], NoReturn],
    method: str,
    url: str,
    *,
    timeout: float | None = None,
    headers: Mapping[str, str] | None = None,
    params: Mapping[str, Any] | None = None,
    json: Mapping[str, Any] | None = None,
    data: Mapping[str, Any] | None = None,
    files: Mapping[str, Any] | list[tuple[str, Any]] | None = None,
) -> requests.Response:
    try:
        response = session.request(
            method,
            url,
            timeout=timeout,
            headers=headers,
            params=params,
            json=json,
            data=data,
            files=files,
        )
    except requests.RequestException as exc:
        msg = f"{label} unreachable"
        raise ProviderUnavailableError(msg, maybe_made=not _never_sent(exc)) from exc
    if response.status_code >= ai_providers_constants().http_error:
        refused(response)
    return response


def parsed[M: BaseModel](
    response: requests.Response,
    model: type[M],
    label: str,
    what: str = "answer",
) -> M:
    try:
        return model.model_validate(response.json())
    except ValueError as exc:
        msg = f"{label}: unreadable {what}"
        raise ProviderUnavailableError(msg) from exc
