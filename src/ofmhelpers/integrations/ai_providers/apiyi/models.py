# Copyright (C) 2026 jpkrajewski

from typing import Annotated, NoReturn

from pydantic import (
    AliasChoices,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    JsonValue,
    model_validator,
)

from ofmhelpers.integrations.ai_providers.apiyi.constants import apiyi_constants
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
lazy from ofmhelpers.integrations.ai_providers.apiyi.keys import group_of

PENDING = frozenset(
    {"submitted", "in_progress", "queued", "pending", "running", "processing"},
)
FAILED = frozenset({"failed", "canceled", "cancelled", "unknown"})
_HTTP_SERVER_ERRORS = range(500, 600)


def _text(value: str | float | None) -> str:
    if value is None:
        return ""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return str(value)
    if isinstance(value, str):
        return value
    msg = "expected text"
    raise ValueError(msg)


Text = Annotated[str, BeforeValidator(_text)]


class ApiyiError(Lenient):
    message: Text = ""
    type: Text = ""
    code: Text = ""


class ApiyiErrorBody(Lenient):
    error: ApiyiError | str | None = None
    code: Text = ""
    message: Text = ""

    def as_error(self) -> ApiyiError:
        if isinstance(self.error, ApiyiError):
            return self.error
        return ApiyiError(message=self.error or self.message, code=self.code)


class ReadError(BaseModel):
    model_config = ConfigDict(frozen=True)

    message: str
    said: str


def _read_error(status: int, text: str) -> ReadError:
    try:
        error = ApiyiErrorBody.model_validate_json(text).as_error()
    except ValueError:  # silent: not JSON: the text is the message
        error = ApiyiError(message=text[:200])
    detail = error.message or "error"
    code = error.code or error.type or "error"
    return ReadError(
        message=f"{apiyi_constants().provider}: {detail} ({code}, HTTP {status})",
        said=f"{detail} {code}",
    )


def _no_channel(message: str, said: str) -> NoReturn:
    group = apiyi_constants().group.search(said)
    model = apiyi_constants().model.search(said)
    expected = apiyi_constants().group_names[
        group_of(model.group(1) if model else "wan")
    ]
    modes = apiyi_constants().billing_mode.search(said)
    wrong_group = group is not None and not group.group(1).lower().startswith(expected)
    per_call = (
        modes is not None
        and apiyi_constants().pay_as_you_go not in modes.group(1).lower()
    )
    if wrong_group or per_call:
        raise ProviderAuthError(
            apiyi_constants().provider,
            f"{message}: needs a pay-as-you-go key of the Wan&HappyHorse group",
        )
    raise ProviderRateLimitError(message)


def raise_for(
    status: int,
    text: str,
    *,
    forbidden_is_refusal: bool = False,
) -> NoReturn:
    read = _read_error(status, text)
    message, said = read.message, read.said
    if status == apiyi_constants().http_auth:
        raise ProviderAuthError(apiyi_constants().provider, message)
    if status == apiyi_constants().http_payment_required or (
        status == apiyi_constants().http_forbidden
        and apiyi_constants().no_money.search(said)
    ):
        no_money = f"{apiyi_constants().provider}: insufficient balance. {message}"
        raise ProviderNoCreditsError(no_money, provider=apiyi_constants().provider)
    if apiyi_constants().no_channel.search(said):
        _no_channel(message, said)
    if status == apiyi_constants().http_forbidden and forbidden_is_refusal:
        flagged = f"{apiyi_constants().provider}: flagged by moderation: {message}"
        raise ProviderGenerationError(flagged)
    if status == apiyi_constants().http_forbidden:
        raise ProviderAuthError(
            apiyi_constants().provider,
            f"{message}: needs a pay-as-you-go key of the Wan&HappyHorse group",
        )
    if status == apiyi_constants().http_too_many:
        raise ProviderRateLimitError(message)
    failure: type[ProviderError] = ProviderInputError
    if status in _HTTP_SERVER_ERRORS:
        failure = ProviderUnavailableError
    raise failure(message)


def raise_for_read(status: int, text: str) -> NoReturn:
    message = _read_error(status, text).message
    if status == apiyi_constants().http_auth:
        raise ProviderAuthError(apiyi_constants().provider, message)
    raise ProviderUnavailableError(message)


class Unwrapped(Lenient):
    @model_validator(mode="before")
    @classmethod
    def _inner(cls, data: JsonValue) -> JsonValue:
        if (
            isinstance(data, dict)
            and "status" not in data
            and isinstance(data.get("data"), dict)
        ):
            return data["data"]
        return data


class ApiyiSubmitOutput(Lenient):
    task_id: Text = ""
    task_status: Text = ""


class ApiyiSubmit(Unwrapped):
    output: ApiyiSubmitOutput | None = None
    request_id: Text = ""
    top_task_id: Text = Field(
        default="",
        validation_alias=AliasChoices("task_id", "id"),
    )

    @property
    def task_id(self) -> str:
        return (self.output.task_id if self.output else "") or self.top_task_id


class ApiyiNativeOutput(Lenient):
    task_status: Text = ""
    video_url: str | None = None
    code: Text = ""
    message: Text = ""


class ApiyiTask(Unwrapped):
    task_id: Text = Field(default="", validation_alias=AliasChoices("task_id", "id"))
    status: Text = ""
    progress: str | int | float | None = None
    result_url: str | None = None
    error: ApiyiError | str | None = None
    fail_reason: Text = ""
    output: ApiyiNativeOutput | None = None

    @property
    def state(self) -> str:
        native = self.output.task_status if self.output else ""
        return (self.status or native).strip().lower()

    @property
    def urls(self) -> list[str]:
        url = self.result_url or (self.output.video_url if self.output else None)
        return [url] if url else []

    @property
    def _said(self) -> str:
        message = self.error.message if isinstance(self.error, ApiyiError) else ""
        plain = self.error if isinstance(self.error, str) else ""
        native = self.output.message if self.output else ""
        return f"{message} {plain} {self.fail_reason} {native}"

    @property
    def unfetched(self) -> bool:
        return apiyi_constants().unfetched.search(self._said) is not None

    @property
    def failure(self) -> str:
        if self.unfetched:
            return (
                f"{apiyi_constants().provider}: Chinese server is slow, try again later"
            )
        if isinstance(self.error, ApiyiError):
            reason, code = self.error.message, self.error.code
        else:
            reason, code = self.error or "", ""
        native = self.output or ApiyiNativeOutput()
        reason = reason or self.fail_reason or native.message
        code = code or native.code
        cited = apiyi_constants().code_in_message.match(reason.strip())
        if cited and not code:
            code, reason = cited.group(1), cited.group(2) or cited.group(1)
        if not reason and not code:
            return f"{apiyi_constants().provider}: task {self.state or 'failed'}"
        reason = reason or f"task {self.state or 'failed'}"
        if apiyi_constants().refused_code.search(code):
            return (
                f"{apiyi_constants().provider}: flagged by moderation: {reason} "
                f"({code})"
            )
        return f"{apiyi_constants().provider}: {reason}" + (
            f" ({code})" if code else ""
        )
