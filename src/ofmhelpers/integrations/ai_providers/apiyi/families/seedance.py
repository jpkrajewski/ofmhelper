# Copyright (C) 2026 jpkrajewski
import logging
from typing import Any, override
lazy from collections.abc import Callable

from pydantic import BaseModel, Field, model_serializer

from ofmhelpers.db.documents.jobs import TaskStatus
from ofmhelpers.integrations.ai_providers.apiyi.client import (
    ApiyiClient,
    refused_moderated,
    refused_read,
)
from ofmhelpers.integrations.ai_providers.apiyi.constants import apiyi_constants
from ofmhelpers.integrations.ai_providers.apiyi.families import Family
from ofmhelpers.integrations.ai_providers.apiyi.families.constants import (
    families_constants,
)
from ofmhelpers.integrations.ai_providers.apiyi.families.dashscope import with_defaults
from ofmhelpers.integrations.ai_providers.base import TaskState
from ofmhelpers.integrations.ai_providers.errors import ProviderUnavailableError
from ofmhelpers.integrations.ai_providers.http import Lenient, parsed
lazy from ofmhelpers.integrations.ai_providers.apiyi.models import Text
lazy from ofmhelpers.integrations.ai_providers.spec import ModelSpec, Payload

logger = logging.getLogger(__name__)
HEADERS = frozendict({"Accept-Encoding": "identity"})
PENDING = frozenset({"queued", "running"})
SUCCEEDED = "succeeded"
FAILED = frozenset({"failed", "expired", "cancelled", "canceled"})


def _cited(prompt: str) -> str:
    return families_constants().seedance_cite.sub(
        lambda prompt_item: (
            f"@{families_constants().cite_as[prompt_item.group(1)]}{prompt_item.group(2)}"
        ),
        prompt,
    )


class SeedanceSubmit(Lenient):
    id: Text = ""


class SeedanceContent(Lenient):
    video_url: str | None = None


class SeedanceError(Lenient):
    code: Text = ""
    message: Text = ""


class SeedanceTask(Lenient):
    id: Text = ""
    status: Text = ""
    content: SeedanceContent | None = None
    error: SeedanceError | None = None
    usage: dict[str, Any] = Field(default_factory=dict)

    @property
    def failure(self) -> str:
        error = self.error or SeedanceError()
        reason = error.message or error.code or f"task {self.status}"
        if families_constants().refused.search(f"{error.code} {error.message}"):
            return (
                f"{apiyi_constants().provider}: flagged by moderation: {reason} "
                f"({error.code})"
            )
        return f"{apiyi_constants().provider}: {reason}" + (
            f" ({error.code})" if error.code else ""
        )


class Link(BaseModel):
    url: str


class Item(BaseModel):
    type: str
    text: str | None = None
    image_url: Link | None = None
    video_url: Link | None = None
    audio_url: Link | None = None
    role: str | None = None


class Body(BaseModel):
    model: str
    content: list[Item]
    settings: dict[str, Any]

    @model_serializer
    def _wire(self) -> dict[str, Any]:
        content = []
        for item in self.content:
            content.append(item.model_dump(exclude_none=True))
        return {"model": self.model, "content": content, **self.settings}


def wire_body(spec: ModelSpec, payload: Payload, link: Callable[[str], str]) -> Body:
    raw = spec.input_schema.get("properties")
    schema = raw if isinstance(raw, dict) else {}
    media_fields = set()
    for media_field in spec.media_fields:
        media_fields.add(media_field.name)
    values = dict(with_defaults(spec, payload).values)
    content = [Item(type="text", text=_cited(str(values.pop("prompt", ""))))]
    first_frame = False
    for name in list(values):
        if name not in media_fields:
            continue
        value = values.pop(name)
        field = schema.get(name)
        role = (
            str(field.get(families_constants().seedance_role, "reference_image"))
            if isinstance(field, dict)
            else ""
        )
        kind = families_constants().kind.get(role, "image_url")
        first_frame |= role == "first_frame"
        refs = value if isinstance(value, list) else [value]
        content.extend(
            Item.model_validate(
                {"type": kind, kind: {"url": link(str(ref))}, "role": role},
            )
            for ref in refs
            if ref
        )
    if "aspect_ratio" in values:
        values["ratio"] = values.pop("aspect_ratio")
    if first_frame and spec.model_id.startswith("doubao-seedance-2-5"):
        values["ratio"] = "adaptive"
    return Body(model=spec.model_id, content=content, settings=values)


class Seedance(Family):
    tag = "seedance"
    prefixes = ("doubao-seedance", "seedance")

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
            families_constants().tasks,
            json=body.model_dump(),
            headers=HEADERS,
            refuse=refused_moderated,
        )
        task_id = parsed(response, SeedanceSubmit, apiyi_constants().provider).id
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
        logger.info("apiyi %s task %s (job %s)", spec.model_id, task_id, job)
        return task_id

    @override
    def status(self, client: ApiyiClient, task_id: str) -> TaskState:
        response = client.call(
            "GET",
            f"{families_constants().tasks}/{task_id}",
            refused_read,
            headers=HEADERS,
        )
        task = parsed(response, SeedanceTask, apiyi_constants().provider)
        state = task.status.lower()
        if state == SUCCEEDED:
            url = task.content.video_url if task.content else None
            if not url:
                msg = (
                    f"{apiyi_constants().provider}: task {task_id} succeeded "
                    "witho"
                    "ut a result"
                )
                raise ProviderUnavailableError(msg)
            logger.info("apiyi seedance %s succeeded: %s", task_id, task.usage)
            return TaskState(state=TaskStatus.DONE, urls=[url])
        if state in PENDING:
            return TaskState(state=TaskStatus.PENDING)
        if state in FAILED:
            logger.info("apiyi seedance %s %s: %s", task_id, state, task.failure)
            return TaskState(state=TaskStatus.FAILED, error=task.failure)
        msg = (
            f"{apiyi_constants().provider}: task {task_id} answered "
            f"status {task.status!r}"
        )
        raise ProviderUnavailableError(msg)
