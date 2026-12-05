# Copyright (C) 2026 jpkrajewski

import logging
from abc import ABC, abstractmethod
from contextlib import contextmanager
from enum import StrEnum
from functools import lru_cache
from pathlib import Path
from types import MappingProxyType
from typing import override
lazy from collections.abc import Callable, Generator

from pydantic import BaseModel, ConfigDict, Field

from ofmhelpers.config import settings
from ofmhelpers.db.documents.jobs import TaskStatus
from ofmhelpers.features.clone_long.constants import clone_long_constants
from ofmhelpers.features.clone_long.domain.models import ProviderCapabilities
from ofmhelpers.features.clone_long.errors import (
    GenerationRateLimitedError,
    GenerationRefusedError,
    GenerationTimeoutError,
    GenerationUnavailableError,
    InvalidGenerationRequestError,
    PermanentGenerationError,
    ProviderAuthenticationError,
    ProviderNotOfferedError,
    SubmitMaybeMadeError,
)
from ofmhelpers.features.clone_pricing.loaders import clone_targets, offered_resolutions
from ofmhelpers.features.clone_pricing.targets import CloneTarget, CloneValues
from ofmhelpers.features.jobs.schema import error_reason
from ofmhelpers.integrations.ai_providers import runner, self_heal, tasks
from ofmhelpers.integrations.ai_providers.base import (
    Provider,
    TaskState,
    callback_url_for,
    uploader,
)
from ofmhelpers.integrations.ai_providers.errors import (
    InvalidInputError,
    ProviderAuthError,
    ProviderError,
    ProviderGenerationError,
    ProviderInputError,
    ProviderRateLimitError,
    ProviderTimeoutError,
    ProviderUnavailableError,
)
from ofmhelpers.integrations.ai_providers.registry import ProviderFactory
lazy from ofmhelpers.integrations.ai_providers.spec import Fields, ModelSpec, Payload

logger = logging.getLogger(__name__)


def long_clone_targets() -> MappingProxyType[str, CloneTarget]:
    return _offered_targets(production=settings.infra.production)


@lru_cache(maxsize=2)
def _offered_targets(*, production: bool) -> MappingProxyType[str, CloneTarget]:
    found: dict[str, CloneTarget] = {}
    for name, target in clone_targets().items():
        testing = ProviderFactory().provider_class(name).testing
        if target.long_clone and not (production and testing):
            found[name] = target
    return MappingProxyType(found)


def long_clone_target(provider: str) -> CloneTarget:
    target = long_clone_targets().get(provider)
    if target is None:
        raise ProviderNotOfferedError(clone_long_constants().provider_gone)
    return target


def long_clone_resolutions() -> list[str]:
    return offered_resolutions(long_clone_targets().values())


class GenerationRequest(BaseModel):
    model_config = ConfigDict(frozen=True)

    prompt: str
    resolution: str
    aspect_ratio: str
    duration: int
    audio: bool
    images: list[str]
    video: str


class GenerationTask(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str


class GenerationStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    REFUSED = "refused"


class GenerationState(BaseModel):
    status: GenerationStatus
    urls: list[str] = Field(default_factory=list)
    error: str | None = None
    cost_usd: float | None = None
    unfetched: bool = False
    no_credits: bool = False


class GenerationGateway(ABC):
    @abstractmethod
    def capabilities(self) -> ProviderCapabilities: ...

    @abstractmethod
    def check(self, request: GenerationRequest) -> None: ...

    @abstractmethod
    def submit(
        self,
        request: GenerationRequest,
        idempotency_slot: int,
    ) -> GenerationTask: ...

    @abstractmethod
    def track(self, task: GenerationTask, idempotency_slot: int) -> None: ...

    @abstractmethod
    def recall(self, idempotency_slot: int) -> GenerationTask | None: ...

    @abstractmethod
    def get_status(self, task_id: str) -> GenerationState: ...

    @abstractmethod
    def wait(self, task_id: str) -> GenerationState: ...

    @abstractmethod
    def settle(self, idempotency_slot: int, state: GenerationState) -> None: ...

    @abstractmethod
    def download(self, task_id: str, destination: Path) -> Path: ...


@contextmanager
def normalized_errors() -> Generator[None]:
    try:
        yield
    except ProviderTimeoutError as exc:
        raise GenerationTimeoutError(str(exc)) from exc
    except ProviderRateLimitError as exc:
        raise GenerationRateLimitedError(str(exc)) from exc
    except ProviderUnavailableError as exc:
        raise GenerationUnavailableError(str(exc)) from exc
    except ProviderAuthError as exc:
        raise ProviderAuthenticationError(str(exc)) from exc
    except (ProviderInputError, InvalidInputError) as exc:
        raise InvalidGenerationRequestError(str(exc)) from exc
    except ProviderGenerationError as exc:
        if error_reason(str(exc)) == clone_long_constants().flagged_reason:
            raise GenerationRefusedError(str(exc)) from exc
        raise PermanentGenerationError(str(exc)) from exc
    except ProviderError as exc:
        raise PermanentGenerationError(str(exc)) from exc


class WanGenerationGateway(GenerationGateway):
    def __init__(self, provider: Provider, target: CloneTarget, job_id: str) -> None:
        self.provider = provider
        self.target = target
        self.spec: ModelSpec = target.spec
        self.job_id = job_id

    @override
    def capabilities(self) -> ProviderCapabilities:
        target = self.target
        properties = self.spec.properties
        duration = properties["duration"]
        ratios: list[str] = []
        if target.aspect and target.aspect in properties:
            for value in properties[target.aspect].enum or []:
                ratio = str(value)
                if ":" in ratio:
                    ratios.append(ratio)
        images = properties.get(target.images)
        most_images = images.max_items if images is not None else None
        return ProviderCapabilities(
            max_reference_duration=target.max_reference_s,
            min_duration=int(duration.minimum) if duration.minimum is not None else 1,
            max_duration=(
                int(duration.maximum)
                if duration.maximum is not None
                else target.max_reference_s
            ),
            supported_resolutions=target.resolutions,
            supported_aspect_ratios=tuple(ratios),
            supports_audio=target.audio in properties,
            supports_chaining=most_images is None
            or most_images >= clone_long_constants().chain_images,
            supports_idempotency=self.provider.idempotent_submit,
        )

    @override
    def check(self, request: GenerationRequest) -> None:
        with normalized_errors():
            self.spec.check(self._values(request).model_dump())

    @override
    def submit(
        self,
        request: GenerationRequest,
        idempotency_slot: int,
    ) -> GenerationTask:
        values = self._values(request)
        provider = self.provider
        spec = self.spec
        with normalized_errors():
            task_id = self._new_task(
                lambda: self._body(values).model_dump(),
                idempotency_slot,
            )
        task = GenerationTask(id=task_id)
        self.track(task, idempotency_slot)
        logger.info(
            "clone-long %s: %s task %s sent",
            self.job_id,
            spec.key,
            task_id,
            extra={
                "job_id": self.job_id,
                "provider": provider.name,
                "model": spec.key,
                "slot": idempotency_slot,
            },
        )
        return task

    def _body(self, values: CloneValues) -> Fields:
        try:
            return self.spec.request(
                values.model_dump(),
                uploader(self.provider, self.spec),
            )
        except ProviderUnavailableError as exc:
            raise ProviderUnavailableError(str(exc), maybe_made=False) from exc

    def _new_task(self, payload: Callable[[], Payload], idempotency_slot: int) -> str:
        try:
            return self_heal.new_task(
                self.provider,
                self.spec,
                payload,
                self.job_id,
                idempotency_slot,
            )
        except ProviderUnavailableError as exc:
            if (
                isinstance(exc, ProviderRateLimitError)
                or not exc.maybe_made
                or self._finds_lost_submit(idempotency_slot)
            ):
                raise
            msg = clone_long_constants().maybe_made.format(provider=self.provider.label)
            raise SubmitMaybeMadeError(msg) from exc

    def _finds_lost_submit(self, idempotency_slot: int) -> bool:
        key = self_heal.job_key(self.job_id, idempotency_slot)
        return self.provider.idempotent_submit or bool(
            callback_url_for(self.provider, key),
        )

    @override
    def track(self, task: GenerationTask, idempotency_slot: int) -> None:
        tasks.remember(
            tasks.ProviderTask(
                job_id=self.job_id,
                part=idempotency_slot,
                provider=self.provider.name,
                model=self.spec.key,
                task_id=task.id,
                api_key=self.provider.api_key,
            ),
        )

    @override
    def recall(self, idempotency_slot: int) -> GenerationTask | None:
        remembered = tasks.recall(self.job_id, idempotency_slot)
        if remembered is None or remembered.model != self.spec.key:
            return None
        return GenerationTask(id=remembered.task_id)

    @override
    def get_status(self, task_id: str) -> GenerationState:
        with normalized_errors():
            return _state(self.provider.status(task_id))

    @override
    def wait(self, task_id: str) -> GenerationState:
        with normalized_errors():
            return _state(runner.wait(self.provider, task_id, self.spec.kind))

    @override
    def settle(self, idempotency_slot: int, state: GenerationState) -> None:
        done = (
            TaskStatus.DONE
            if state.status == GenerationStatus.SUCCEEDED
            else TaskStatus.FAILED
        )
        tasks.settle(self.job_id, idempotency_slot, done, state.cost_usd)

    @override
    def download(self, task_id: str, destination: Path) -> Path:
        state = self.get_status(task_id)
        if not state.urls:
            msg = f"{self.provider.label}: task {task_id} has no result yet"
            raise GenerationUnavailableError(msg)
        raw = Path(settings.aigen.out_dir) / f"{self.provider.name}_{task_id}.mp4"
        raw.parent.mkdir(parents=True, exist_ok=True)
        with normalized_errors():
            fetched = self_heal.download(self.provider, state.urls[0], raw)
        destination.parent.mkdir(parents=True, exist_ok=True)
        moving = destination.with_suffix(".part.mp4")
        fetched.replace(moving)
        moving.replace(destination)
        return destination

    def _values(self, request: GenerationRequest) -> CloneValues:
        return CloneValues(
            target=self.target,
            prompt=request.prompt,
            resolution=request.resolution,
            duration=request.duration,
            audio=request.audio,
            images=request.images,
            video=request.video,
            aspect_ratio=request.aspect_ratio,
        )


def _state(raw: TaskState) -> GenerationState:
    if raw.state == TaskStatus.PENDING:
        status = GenerationStatus.RUNNING
    elif raw.state == TaskStatus.DONE:
        status = GenerationStatus.SUCCEEDED if raw.urls else GenerationStatus.RUNNING
    elif error_reason(raw.error) == clone_long_constants().flagged_reason:
        status = GenerationStatus.REFUSED
    else:
        status = GenerationStatus.FAILED
    return GenerationState(
        status=status,
        urls=raw.urls,
        error=raw.error,
        cost_usd=raw.cost_usd,
        unfetched=raw.unfetched,
        no_credits=raw.no_credits,
    )
