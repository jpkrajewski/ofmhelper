# Copyright (C) 2026 jpkrajewski

from typing import NoReturn

from pydantic import Field

from ofmhelpers.integrations.ai_providers.errors import (
    ProviderAuthError,
    ProviderError,
    ProviderGenerationError,
    ProviderInputError,
    ProviderNoCreditsError,
    ProviderRateLimitError,
    ProviderUnavailableError,
)
from ofmhelpers.integrations.ai_providers.http import Lenient
from ofmhelpers.integrations.ai_providers.runninghub.constants import (
    runninghub_constants,
)

_HTTP_SERVER_ERRORS = range(500, 600)

PENDING = frozenset({"CREATE", "QUEUED", "RUNNING"})
SUCCESS = "SUCCESS"
FAILED = frozenset({"FAILED"})


def raise_for(code: int, message: str) -> NoReturn:
    text = f"{runninghub_constants().provider}: {message or 'error'} (code {code})"
    if (
        code in runninghub_constants().auth
        or code == runninghub_constants().http_unauthorized
    ):
        raise ProviderAuthError(runninghub_constants().provider, text)
    if code in runninghub_constants().no_credits:
        raise ProviderNoCreditsError(text, provider=runninghub_constants().provider)
    if (
        code in runninghub_constants().rate_limited
        or code == runninghub_constants().http_rate_limited
    ):
        raise ProviderRateLimitError(text)
    if code in runninghub_constants().refused:
        raise ProviderGenerationError(text)
    error: type[ProviderError] = ProviderInputError
    if code in runninghub_constants().retryable or code in _HTTP_SERVER_ERRORS:
        error = ProviderUnavailableError
    raise error(text)


def is_no_credits(code: int) -> bool:
    return code in runninghub_constants().no_credits


def as_code(value: str | int | None) -> int:
    try:
        return int(value or 0)
    except TypeError, ValueError:  # silent: empty or not a number: no code
        return 0


class RhResult(Lenient):
    url: str | None = None
    output_type: str | None = Field(default=None, alias="outputType")


class RhUsage(Lenient):
    consume_money: str | float | None = Field(default=None, alias="consumeMoney")
    consume_coins: str | float | None = Field(default=None, alias="consumeCoins")
    third_party_money: str | float | None = Field(
        default=None,
        alias="thirdPartyConsumeMoney",
    )
    cost_time_s: str | float | None = Field(default=None, alias="taskCostTime")


class RhTask(Lenient):
    task_id: str = Field(default="", alias="taskId")
    status: str = ""
    error_code: str | int | None = Field(default=None, alias="errorCode")
    error_message: str | None = Field(default=None, alias="errorMessage")
    results: list[RhResult] | None = None
    usage: RhUsage | None = None

    @property
    def code(self) -> int:
        return as_code(self.error_code)

    def raise_for_error(self) -> None:
        if not self.status and self.code:
            raise_for(self.code, self.error_message or "")

    @property
    def urls(self) -> list[str]:
        urls_2: list[str] = []
        for result in self.results or []:
            if result.url:
                urls_2.append(result.url)
        return urls_2

    @property
    def failure(self) -> str:
        reason = self.error_message or "generation failed"
        return f"{reason} (code {self.code})" if self.code else reason


class RhUploadData(Lenient):
    download_url: str | None = None
    filename: str | None = None


class RhUpload(Lenient):
    code: int | None = None
    msg: str | None = None
    message: str | None = None
    data: RhUploadData | None = None

    def url(self) -> str:
        if self.data is not None and self.data.download_url:
            return self.data.download_url
        text = self.msg or self.message or "upload refused"
        if "apikey" in text.lower().replace(" ", ""):
            raise ProviderAuthError(
                runninghub_constants().provider,
                f"{runninghub_constants().provider}: {text}",
            )
        raise_for(self.code or 1, text)
