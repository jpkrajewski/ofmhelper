# Copyright (C) 2026 jpkrajewski
import logging
from typing import Any, override
lazy from collections.abc import Callable

from pydantic import BaseModel, model_serializer

from ofmhelpers.db.documents.jobs import TaskStatus
from ofmhelpers.integrations.ai_providers.apiyi.client import (
    ApiyiClient,
    refused_read,
)
from ofmhelpers.integrations.ai_providers.apiyi.constants import apiyi_constants
from ofmhelpers.integrations.ai_providers.apiyi.families import Family
from ofmhelpers.integrations.ai_providers.apiyi.families.constants import (
    families_constants,
)
from ofmhelpers.integrations.ai_providers.apiyi.models import (
    FAILED,
    PENDING,
    ApiyiSubmit,
    ApiyiTask,
)
from ofmhelpers.integrations.ai_providers.base import TaskState
from ofmhelpers.integrations.ai_providers.errors import ProviderUnavailableError
from ofmhelpers.integrations.ai_providers.http import parsed
from ofmhelpers.integrations.ai_providers.spec import Fields
lazy from ofmhelpers.integrations.ai_providers.spec import ModelSpec, Payload

logger = logging.getLogger(__name__)


def cited(prompt: str) -> str:
    return families_constants().cite.sub(
        lambda prompt_item: f"{prompt_item.group(1)} {prompt_item.group(2)}",
        prompt,
    )


class Media(BaseModel):
    type: str
    url: str


class Body(BaseModel):
    model: str
    prompts: dict[str, Any]
    media: list[Media]
    parameters: dict[str, Any]

    @model_serializer
    def _wire(self) -> dict[str, Any]:
        inputs = dict(self.prompts)
        if self.media:
            model_dump_results = []
            for media_item in self.media:
                model_dump_results.append(media_item.model_dump())
            inputs["media"] = model_dump_results
        return {"model": self.model, "input": inputs, "parameters": self.parameters}


def with_defaults(spec: ModelSpec, payload: Payload) -> Fields:
    raw = spec.input_schema.get("properties")
    schema = raw if isinstance(raw, dict) else {}
    values: dict[str, Any] = {}
    for name, field in schema.items():
        if isinstance(field, dict) and "default" in field:
            values[name] = field["default"]
    values.update(payload)
    return Fields(values=values)


def wire_body(
    spec: ModelSpec,
    payload: Payload,
    link: Callable[[str], str] = str,
) -> Body:
    raw = spec.input_schema.get("properties")
    schema = raw if isinstance(raw, dict) else {}
    media_fields = set()
    for media_field in spec.media_fields:
        media_fields.add(media_field.name)
    prompts: dict[str, Any] = {}
    parameters: dict[str, Any] = {}
    media: list[Media] = []
    for name, value in with_defaults(spec, payload).values.items():
        if name in media_fields:
            field = schema.get(name)
            role = (
                str(
                    field.get(
                        families_constants().role,
                        families_constants().default_role,
                    ),
                )
                if isinstance(field, dict)
                else families_constants().default_role
            )
            refs = value if isinstance(value, list) else [value]
            medias = []
            for ref in refs:
                if ref:
                    medias.append(Media(type=role, url=link(str(ref))))
            media += medias
        elif name in families_constants().input_fields:
            prompts[name] = cited(value) if isinstance(value, str) else value
        else:
            parameters[families_constants().parameter_names.get(name, name)] = value
    return Body(
        model=spec.model_id,
        prompts=prompts,
        media=media,
        parameters=parameters,
    )


class DashScope(Family):
    tag = ""
    prefixes = ("wan3", "wan2.7", "happyhorse")

    @override
    def submit(
        self,
        client: ApiyiClient,
        spec: ModelSpec,
        payload: Payload,
        job: str,
    ) -> str:
        body = wire_body(spec, payload, client.link)
        response = client.submit(
            families_constants().submit_path,
            json=body.model_dump(),
            headers=families_constants().async_header,
        )
        task_id = parsed(response, ApiyiSubmit, apiyi_constants().provider).task_id
        if not task_id:
            logger.error(
                "apiyi %s answered 200 without a task id (job %s): %s",
                spec.model_id,
                job,
                response.text[:2000],
            )
            msg = (
                f"{apiyi_constants().provider}: {spec.model_id} answered without a "
                "task id"
            )
            raise ProviderUnavailableError(msg)
        logger.info(
            "apiyi %s task %s %s (job %s)",
            spec.model_id,
            task_id,
            body.parameters,
            job,
        )
        return task_id

    @override
    def status(self, client: ApiyiClient, task_id: str) -> TaskState:
        response = client.call(
            "GET",
            f"{families_constants().tasks_path}/{task_id}",
            refused_read,
        )
        task = parsed(response, ApiyiTask, apiyi_constants().provider)
        if task.state in apiyi_constants().completed:
            if not task.urls:
                msg = (
                    f"{apiyi_constants().provider}: task {task_id} completed "
                    "witho"
                    "ut a result"
                )
                raise ProviderUnavailableError(msg)
            logger.info("apiyi task %s %s", task_id, task.state)
            return TaskState(state=TaskStatus.DONE, urls=task.urls)
        if task.state in PENDING:
            return TaskState(state=TaskStatus.PENDING)
        if task.state in FAILED:
            logger.info("apiyi task %s %s: %s", task_id, task.state, task.failure)
            return TaskState(
                state=TaskStatus.FAILED,
                error=task.failure,
                unfetched=task.unfetched,
            )
        msg = (
            f"{apiyi_constants().provider}: task {task_id} answered "
            f"status {task.state!r}"
        )
        raise ProviderUnavailableError(msg)
