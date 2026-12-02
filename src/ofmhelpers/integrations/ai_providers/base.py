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

    def callback_url(self, job_key: str) -> str:  # noqa: ARG002
        return ""

    @classmethod
    def callback_task_id(
        cls,
        raw: bytes,  # noqa: ARG003
        headers: Mapping[str, str],  # noqa: ARG003
    ) -> str | None:
        return None

    @classmethod
    def callback_signed(cls) -> bool:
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

    @classmethod
    def key_slot(cls, model_id: str) -> str:  # noqa: ARG003
        return cls.name

    @classmethod
    def slot_of_key(cls, api_key: str) -> str | None:  # noqa: ARG003
        return None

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
