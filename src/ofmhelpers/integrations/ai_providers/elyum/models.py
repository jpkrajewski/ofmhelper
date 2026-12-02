# Copyright (C) 2026 jpkrajewski

from typing import NoReturn

from pydantic import Field

from ofmhelpers.integrations.ai_providers.elyum.constants import elyum_constants
from ofmhelpers.integrations.ai_providers.errors import (
    ProviderAuthError,
    ProviderError,
    ProviderInputError,
    ProviderNoCreditsError,
    ProviderRateLimitError,
    ProviderUnavailableError,
)
from ofmhelpers.integrations.ai_providers.http import Lenient

_HTTP_SERVER_ERRORS = range(500, 600)

PENDING = frozenset({"queued", "running"})
SUCCEEDED = "succeeded"
FAILED = frozenset({"failed", "canceled", "cancelled"})


class ElyumError(Lenient):
    code: str = ""
    message: str = ""
    param: str | None = None
    fix: str | None = None
    retry_after: float | None = None
    request_id: str | None = None


class ElyumErrorBody(Lenient):
    error: ElyumError | None = None


def raise_for(status: int, text: str) -> NoReturn:
    try:
        error = ElyumErrorBody.model_validate_json(text).error or ElyumError()
    except ValueError:  # silent: not JSON: the text is the message
        error = ElyumError(message=text[:200])
    detail = error.message or "error"
    if error.param:
        detail = f"{detail} [{error.param}]"
    message = (
        f"{elyum_constants().provider}: {detail} ({error.code or 'error'}, "
        "HT"
        f"TP {status})"
    )
    if error.code in elyum_constants().auth or status in elyum_constants().http_auth:
        raise ProviderAuthError(elyum_constants().provider, message)
    if (
        error.code in elyum_constants().no_money
        or status == elyum_constants().http_payment_required
    ):
        no_money = f"{elyum_constants().provider}: insufficient balance. {message}"
        raise ProviderNoCreditsError(no_money, provider=elyum_constants().provider)
    if (
        error.code in elyum_constants().try_again
        or status == elyum_constants().http_too_many
    ):
        raise ProviderRateLimitError(message, retry_after_s=error.retry_after)
    failure: type[ProviderError] = ProviderInputError
    if status in _HTTP_SERVER_ERRORS:
        failure = ProviderUnavailableError
    raise failure(message)


class ElyumFile(Lenient):
    id: str
    type: str | None = None
    bytes: int | None = None


class ElyumOutput(Lenient):
    index: int = 0
    url: str | None = None
    type: str | None = None
    duration: float | None = None


class ElyumUsage(Lenient):
    usd: float | None = None
    billed: str | None = None


class ElyumGenError(Lenient):
    code: str = ""
    message: str = ""


class ElyumGeneration(Lenient):
    id: str
    status: str
    outputs: list[ElyumOutput] = Field(default_factory=list)
    usage: ElyumUsage | None = None
    error: ElyumGenError | None = None

    @property
    def urls(self) -> list[str]:
        urls_2: list[str] = []
        for output in sorted(self.outputs, key=lambda output: output.index):
            if output.url:
                urls_2.append(output.url)
        return urls_2

    @property
    def failure(self) -> str:
        if self.error is None:
            return f"{elyum_constants().provider}: generation {self.status}"
        reason = self.error.message or self.error.code or self.status
        if self.error.code == elyum_constants().refused:
            return (
                f"{elyum_constants().provider}: flagged by moderation: {reason} "
                f"({self.error.code})"
            )
        return (
            f"{elyum_constants().provider}: {reason} ({self.error.code or self.status})"
        )
