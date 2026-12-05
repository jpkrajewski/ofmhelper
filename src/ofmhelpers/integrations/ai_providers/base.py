# Copyright (C) 2026 jpkrajewski

import inspect
import logging
from abc import ABC, abstractmethod
from contextlib import contextmanager
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, ClassVar

import requests
from pydantic import BaseModel, Field
from redis.exceptions import LockError, RedisError

from ofmhelpers.cache.redis import get_redis
from ofmhelpers.config import settings
from ofmhelpers.db.documents.jobs import TaskStatus
from ofmhelpers.integrations import outbound
from ofmhelpers.integrations.ai_providers.errors import ProviderUnavailableError
from ofmhelpers.integrations.ai_providers.schema import KeySlot
lazy from ofmhelpers.integrations.ai_providers.spec import ModelSpec, Payload

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator, Mapping

logger = logging.getLogger(__name__)


class TaskState(BaseModel):
    state: TaskStatus
    urls: list[str] = Field(default_factory=list)
    error: str | None = None
    no_credits: bool = False
    unfetched: bool = False
    cost_usd: float | None = None


class Provider(ABC):
    name: ClassVar[str]
    label: ClassVar[str]
    needs_key: ClassVar[bool] = True
    idempotent_submit: ClassVar[bool] = False
    testing: ClassVar[bool] = False

    def __init__(self, api_key: str) -> None:
        self.api_key = api_key

    def min_poll_interval_s(self) -> float:
        return 0

    @classmethod
    def notice(cls) -> str:
        return ""

    def send_lighter(self) -> bool:
        return False

    @classmethod
    def catalog_path(cls) -> Path:
        return Path(inspect.getfile(cls)).with_name("catalog.json")

    @classmethod
    @abstractmethod
    def default_key(cls) -> str | None: ...

    @classmethod
    def env_keys(cls) -> list[str]:
        key = cls.default_key()
        return [key] if key else []

    @classmethod
    def key_slots(cls) -> list[KeySlot]:
        return [KeySlot(id=cls.name, label=cls.label)]

    @abstractmethod
    def upload(self, path: Path, max_bytes: int | None = None) -> str: ...

    @abstractmethod
    def submit(
        self,
        spec: ModelSpec,
        payload: Payload,
        idempotency_key: str,
    ) -> str: ...

    @abstractmethod
    def status(self, task_id: str) -> TaskState: ...

    def download(self, url: str, dest: Path) -> Path:
        try:
            with outbound.get(
                url,
                stream=True,
                timeout=settings.aigen.download_timeout_s,
            ) as response:
                response.raise_for_status()
                with dest.open("wb") as f:
                    f.writelines(response.iter_content(1 << 16))
        except requests.RequestException as exc:
            dest.unlink(missing_ok=True)
            msg = f"{self.label}: could not download {url}"
            raise ProviderUnavailableError(msg) from exc
        return dest


class CallbackProvider(Provider):
    @abstractmethod
    def callback_url(self, job_key: str) -> str: ...

    @classmethod
    @abstractmethod
    def callback_task_id(cls, raw: bytes, headers: Mapping[str, str]) -> str | None: ...

    @classmethod
    @abstractmethod
    def callback_signed(cls) -> bool: ...


class SlottedKeysProvider(Provider):
    @classmethod
    @abstractmethod
    def key_slot(cls, model_id: str) -> str: ...

    @classmethod
    @abstractmethod
    def slot_of_key(cls, api_key: str) -> str | None: ...


def callback_url_for(provider: Provider, job_key: str) -> str:
    if isinstance(provider, CallbackProvider):
        return provider.callback_url(job_key)
    return ""


def callback_task_id_for(
    cls: type[Provider],
    raw: bytes,
    headers: Mapping[str, str],
) -> str | None:
    if issubclass(cls, CallbackProvider):
        return cls.callback_task_id(raw, headers)
    return None


def key_slot_for(cls: type[Provider], model_id: str) -> str:
    if issubclass(cls, SlottedKeysProvider):
        return cls.key_slot(model_id)
    return cls.name


def slot_of_key_for(cls: type[Provider], api_key: str) -> str | None:
    if issubclass(cls, SlottedKeysProvider):
        return cls.slot_of_key(api_key)
    return None


def uploader(provider: Provider, spec: ModelSpec) -> Callable[[Path], str]:
    if spec.max_upload_bytes is None:
        return provider.upload
    return partial(provider.upload, max_bytes=spec.max_upload_bytes)


@contextmanager
def upload_lock(cache_key: str) -> Iterator[None]:
    wait_s = settings.aigen.upload_lock_s
    lock = None
    try:
        lock = get_redis().lock(
            f"lock:{cache_key}",
            timeout=wait_s,
            blocking_timeout=wait_s,
        )
        held = bool(lock.acquire())
    except RedisError:
        logger.warning("upload lock unavailable for %s", cache_key, exc_info=True)
        held = False
    try:
        yield
    finally:
        if held and lock is not None:
            try:
                lock.release()
            except RedisError, LockError:
                logger.warning(
                    "upload lock for %s not released",
                    cache_key,
                    exc_info=True,
                )
