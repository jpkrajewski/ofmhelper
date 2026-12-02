# Copyright (C) 2026 jpkrajewski

from typing import Any, override
lazy from pathlib import Path

from pydantic import BaseModel, model_serializer

from ofmhelpers.config import settings
from ofmhelpers.db.documents.jobs import TaskStatus
from ofmhelpers.integrations.ai_providers.base import Provider, TaskState
from ofmhelpers.integrations.ai_providers.constants import ProviderType
from ofmhelpers.integrations.ai_providers.elyum.client import ElyumClient
from ofmhelpers.integrations.ai_providers.elyum.constants import elyum_constants
from ofmhelpers.integrations.ai_providers.elyum.models import FAILED, PENDING, SUCCEEDED
from ofmhelpers.integrations.ai_providers.errors import ProviderUnavailableError
lazy from ofmhelpers.integrations.ai_providers.spec import ModelSpec, Payload


class ElyumProvider(Provider):
    name = ProviderType.ELYUM
    label = elyum_constants().provider
    idempotent_submit = True

    def __init__(self, api_key: str) -> None:
        super().__init__(api_key)
        self.client = ElyumClient(api_key)

    @classmethod
    @override
    def default_key(cls) -> str | None:
        return settings.elyum.api_key_admin

    @override
    def upload(self, path: Path, max_bytes: int | None = None) -> str:
        return self.client.upload(path, max_bytes)

    @override
    def submit(self, spec: ModelSpec, payload: Payload, idempotency_key: str) -> str:
        body = wire_body(spec, payload).model_dump()
        return self.client.create(body, idempotency_key).id

    @override
    def status(self, task_id: str) -> TaskState:
        generation = self.client.get(task_id)
        if generation.status == SUCCEEDED:
            if not generation.urls:
                msg = (
                    f"{elyum_constants().provider}: generation {task_id} succeeded "
                    "without a result"
                )
                raise ProviderUnavailableError(msg)
            return TaskState(
                state=TaskStatus.DONE,
                urls=generation.urls,
                cost_usd=generation.usage.usd if generation.usage else None,
            )
        if generation.status in PENDING:
            return TaskState(state=TaskStatus.PENDING)
        if generation.status in FAILED:
            return TaskState(state=TaskStatus.FAILED, error=generation.failure)
        msg = (
            f"{elyum_constants().provider}: generation {task_id} answered "
            f"status {generation.status!r}"
        )
        raise ProviderUnavailableError(msg)


class Input(BaseModel):
    role: str
    file: str | None = None
    url: str | None = None


class Body(BaseModel):
    model: str
    settings: dict[str, Any]
    inputs: list[Input]

    @model_serializer
    def _wire(self) -> dict[str, Any]:
        body = {"model": self.model, **self.settings}
        if self.inputs:
            model_dump_results = []
            for inputs_item in self.inputs:
                model_dump_results.append(inputs_item.model_dump(exclude_none=True))
            body["inputs"] = model_dump_results
        return body


def _input(role: str, value: str) -> Input:
    if value.startswith(elyum_constants().file_id_prefix):
        return Input(role=role, file=value)
    return Input(role=role, url=value)


def wire_body(spec: ModelSpec, payload: Payload) -> Body:
    raw = spec.input_schema.get("properties")
    schema = raw if isinstance(raw, dict) else {}
    media = set()
    for media_field in spec.media_fields:
        media.add(media_field.name)
    given: dict[str, Any] = {}
    inputs: list[Input] = []
    for name, value in payload.items():
        if name not in media:
            given[name] = value
            continue
        field = schema.get(name)
        role = (
            str(field.get(elyum_constants().role, elyum_constants().default_role))
            if isinstance(field, dict)
            else elyum_constants().default_role
        )
        values = value if isinstance(value, list) else [value]
        _inputs = []
        for value_item in values:
            if value_item:
                _inputs.append(_input(role, str(value_item)))
        inputs += _inputs
    if isinstance(given.get("prompt"), str):
        given["prompt"] = elyum_constants().cite.sub(
            lambda given_item: f"@{given_item.group(1).lower()}{given_item.group(2)}",
            given["prompt"],
        )
    return Body(model=spec.model_id, settings=given, inputs=inputs)
