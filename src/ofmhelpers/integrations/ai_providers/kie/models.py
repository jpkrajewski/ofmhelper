# Copyright (C) 2026 jpkrajewski

import json
from http import HTTPStatus
from typing import NoReturn

from pydantic import Field

from ofmhelpers.integrations.ai_providers.errors import (
    ProviderAuthError,
    ProviderError,
    ProviderInputError,
    ProviderNoCreditsError,
    ProviderRateLimitError,
    ProviderUnavailableError,
)
from ofmhelpers.integrations.ai_providers.http import Lenient
from ofmhelpers.integrations.ai_providers.kie.constants import kie_constants

SUCCESS = "success"
FAIL = "fail"


class KieEnvelope(Lenient):
    code: int
    msg: str | None = None

    def raise_for_code(self) -> None:
        if self.code != kie_constants().ok_code:
            raise_for(self.code, self.msg or "")


def raise_for(code: int, message: str, retry_after_s: float | None = None) -> NoReturn:
    text = f"{kie_constants().provider}: {message or 'error'} (code {code})"
    if code in kie_constants().auth_codes:
        raise ProviderAuthError(kie_constants().provider, text)
    if code == kie_constants().no_credits:
        raise ProviderNoCreditsError(text, provider=kie_constants().provider)
    if code == kie_constants().rate_limited:
        raise ProviderRateLimitError(text, retry_after_s)
    error: type[ProviderError] = ProviderInputError
    if (
        code in kie_constants().retryable_codes
        or code >= HTTPStatus.INTERNAL_SERVER_ERROR
    ):
        error = ProviderUnavailableError
    raise error(text)


class KieTaskId(Lenient):
    task_id: str = Field(alias="taskId")


class KieCreateResponse(KieEnvelope):
    data: KieTaskId | None = None


class KieRecord(Lenient):
    task_id: str = Field(alias="taskId")
    state: str | None = None
    result_json: str | None = Field(default=None, alias="resultJson")
    fail_msg: str | None = Field(default=None, alias="failMsg")
    credits: float | None = Field(default=None, alias="creditsConsumed")
    cost_time_ms: int | None = Field(default=None, alias="costTime")

    @property
    def result_urls(self) -> list[str]:
        if not self.result_json:
            return []
        urls = json.loads(self.result_json).get("resultUrls") or []
        strs: list[str] = []
        for url in urls:
            strs.append(str(url))
        return strs


class KieRecordResponse(KieEnvelope):
    data: KieRecord | None = None


class KieUploadData(Lenient):
    download_url: str = Field(alias="downloadUrl")


class KieUploadResponse(Lenient):
    success: bool = False
    code: int | None = None
    msg: str | None = None
    data: KieUploadData | None = None

    def url(self) -> str:
        if not self.success or self.data is None:
            raise_for(self.code or 401, self.msg or "upload rejected")
        return self.data.download_url
