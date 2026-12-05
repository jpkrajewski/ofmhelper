# Copyright (C) 2026 jpkrajewski

import hashlib
import logging
import time
from abc import ABC, abstractmethod
from http import HTTPStatus
from typing import TYPE_CHECKING, Any, ClassVar
lazy from datetime import date

import requests
from pydantic import BaseModel, ConfigDict, Field, JsonValue, ValidationError
from redis import RedisError

from ofmhelpers.cache import get_redis
from ofmhelpers.config import settings
from ofmhelpers.integrations import outbound
from ofmhelpers.integrations.short_links import provider_infos
from ofmhelpers.integrations.short_links.errors import (
    AuthError,
    LinkError,
    QuotaError,
    RateLimitedError,
)
from ofmhelpers.integrations.short_links.providers.constants import (
    short_links_constants,
)
lazy from ofmhelpers.db.documents.short_links import Usage
lazy from ofmhelpers.db.short_links.catalog.schema import (
    LinkDays,
    LinkHours,
    NewLink,
    ProviderInfo,
    RemoteLink,
    RemoteListing,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable

logger = logging.getLogger(__name__)


class RequestHeaders(BaseModel):
    pass


class ProviderErrorDetail(BaseModel):
    message: str | None = None
    code: str | None = None


class ProviderError(BaseModel):
    error: str | ProviderErrorDetail | None = None
    message: str | None = None
    details: list[JsonValue] = Field(default_factory=list)
    code: str | None = None

    @property
    def error_code(self) -> str | None:
        if isinstance(self.error, ProviderErrorDetail) and self.error.code:
            return self.error.code
        return self.code

    def text(self) -> str:
        error = self.error
        if isinstance(error, ProviderErrorDetail):
            error = error.message
        parts: list[str] = []
        if error:
            parts.append(error)
        if self.message and self.message != error:
            parts.append(self.message)
        if self.details:
            parts.append("; ".join(map(str, self.details[:3])))
        return ": ".join(parts)


class WireModel(BaseModel):
    model_config = ConfigDict(hide_input_in_errors=True)


def listed[T](
    provider: str,
    rows: Iterable[T],
    make: Callable[[T], RemoteLink],
) -> RemoteListing:
    found = RemoteListing()
    for row in rows:
        try:
            found.links.append(make(row))
        except ValidationError:
            found.complete = False
            logger.warning(
                "%s: a listed link was dropped: %s",
                provider,
                row,
                exc_info=True,
            )
    return found


class LinkProvider(ABC):
    key: ClassVar[str]

    def __init__(self, api_key: str) -> None:
        self.api_key = api_key
        self._session = outbound.mount(requests.Session())
        self._last_call = 0.0

    @classmethod
    def info(cls) -> ProviderInfo:
        return provider_infos()[cls.key]

    @classmethod
    def label(cls) -> str:
        return cls.info().label

    @classmethod
    def default_key(cls) -> str | None:
        return settings.links.admin_key(cls.key)

    @abstractmethod
    def _headers(self) -> RequestHeaders: ...

    @staticmethod
    def _problem(response: requests.Response) -> ProviderError | None:
        try:
            return ProviderError.model_validate_json(response.content)
        except ValidationError:  # silent: not a JSON error body: the text is the error
            return None

    def _error(self, response: requests.Response) -> str:
        problem = self._problem(response)
        shown = problem.text() if problem else ""
        return shown or f"{self.label()} answered HTTP {response.status_code}"

    def _wait_turn(self, gap_s: float) -> None:
        if gap_s <= 0:
            return
        digest = hashlib.sha256(self.api_key.encode()).hexdigest()[:16]
        try:
            wait = float(
                get_redis().eval(
                    short_links_constants().turn_script,
                    1,
                    f"links:turn:{self.key}:{digest}",
                    time.time(),
                    gap_s,
                ),
            )
        except RedisError:
            logger.warning("link throttle: Redis unreachable", exc_info=True)
            wait = self._last_call + gap_s - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        self._last_call = time.monotonic()

    def _call(
        self,
        method: str,
        path: str,
        json: dict[str, Any] | None = None,
        params: dict[str, str | int] | None = None,
    ) -> requests.Response:
        info = self.info()
        self._wait_turn(info.min_interval_s)
        try:
            response = self._session.request(
                method,
                info.base_url + path,
                headers=self._headers().model_dump(by_alias=True),
                timeout=settings.links.request_timeout_s,
                json=json,
                params=params,
            )
        except requests.RequestException as exc:
            logger.warning("%s %s %s failed", self.key, method, path, exc_info=True)
            msg = f"{info.label} did not answer: try again"
            raise LinkError(msg) from exc
        if response.status_code == HTTPStatus.UNAUTHORIZED:
            msg = f"{info.label} refused the API key: {self._error(response)}"
            raise AuthError(msg)
        if response.status_code == HTTPStatus.PAYMENT_REQUIRED:
            msg = f"{info.label} plan limit reached: {self._error(response)}"
            raise QuotaError(msg)
        if response.status_code == HTTPStatus.TOO_MANY_REQUESTS:
            msg = f"{info.label} rate limit reached: {self._error(response)}"
            raise RateLimitedError(msg)
        return response

    def _failed(self, response: requests.Response, what: str) -> LinkError:
        logger.warning(
            "%s %s failed: HTTP %s %s",
            self.key,
            what,
            response.status_code,
            response.text[:200],
        )
        return LinkError(f"{self.label()} could not {what}: {self._error(response)}")

    def _unreadable(
        self,
        response: requests.Response,
        what: str,
        refusal: ValidationError,
    ) -> LinkError:
        logger.warning(
            "%s %s: unreadable answer: HTTP %s %s",
            self.key,
            what,
            response.status_code,
            response.text[:200],
            exc_info=refusal,
        )
        return LinkError(f"{self.label()} sent an answer we could not read: try again")

    @abstractmethod
    def create(self, link: NewLink) -> RemoteLink: ...

    @abstractmethod
    def list_links(self) -> RemoteListing: ...

    @abstractmethod
    def daily(
        self,
        remote_ids: list[str],
        start: date,
        end: date,
    ) -> list[LinkDays]: ...

    @abstractmethod
    def hourly(self, remote_ids: list[str], day: date) -> list[LinkHours]: ...

    @abstractmethod
    def enable_adult(self, remote_id: str) -> None: ...

    @abstractmethod
    def set_destination(self, remote_id: str, destination: str) -> None: ...

    @abstractmethod
    def delete(self, remote_id: str) -> None: ...

    @abstractmethod
    def usage(self) -> Usage: ...


class LocalKeyProvider(LinkProvider):
    @classmethod
    @abstractmethod
    def local_key(cls, user_id: int) -> str | None: ...


def local_key_for(cls: type[LinkProvider], user_id: int) -> str | None:
    if issubclass(cls, LocalKeyProvider):
        return cls.local_key(user_id)
    return None
