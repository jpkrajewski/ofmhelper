# Copyright (C) 2026 jpkrajewski

import logging
import time
from typing import override
lazy from pathlib import Path

from pydantic import BaseModel, Field, JsonValue

from ofmhelpers.config import settings
from ofmhelpers.config.types import ImageLimits
from ofmhelpers.db.documents.jobs import TaskStatus
from ofmhelpers.integrations.ai_providers.apiyi.client import (
    ApiyiClient,
    refused_read,
)
from ofmhelpers.integrations.ai_providers.apiyi.constants import apiyi_constants
from ofmhelpers.integrations.ai_providers.apiyi.families import DownloadingFamily
from ofmhelpers.integrations.ai_providers.apiyi.families.constants import (
    families_constants,
)
from ofmhelpers.integrations.ai_providers.apiyi.families.dashscope import with_defaults
from ofmhelpers.integrations.ai_providers.base import TaskState
from ofmhelpers.integrations.ai_providers.errors import (
    ProviderError,
    ProviderUnavailableError,
)
from ofmhelpers.integrations.ai_providers.http import Lenient, parsed
lazy from ofmhelpers.integrations.ai_providers.apiyi.models import Text
lazy from ofmhelpers.integrations.ai_providers.spec import ModelSpec, Payload

logger = logging.getLogger(__name__)
PENDING = frozenset({"queued", "in_progress", "processing", "submitted"})
FAILED = frozenset({"failed", "cancelled", "canceled", "expired"})
_IMAGE = ImageLimits(max_bytes=10 * 1000 * 1000, max_side=4096)


class VeoError(Lenient):
    message: Text = ""
    code: Text = ""


class VeoTask(Lenient):
    id: Text = Field(default="")
    task_id: Text = ""
    status: Text = ""
    video_url: str | None = None
    error: VeoError | str | None = None

    @property
    def own_id(self) -> str:
        return self.task_id or self.id

    @property
    def failure(self) -> str:
        if isinstance(self.error, VeoError):
            reason = self.error.message or self.error.code
        else:
            reason = self.error or ""
        reason = reason or f"task {self.status}"
        if "PUBLIC_" in reason or "safety" in reason.lower():
            return f"{apiyi_constants().provider}: flagged by moderation: {reason}"
        return f"{apiyi_constants().provider}: {reason}"


class Metadata(BaseModel):
    resolution: str
    aspect_ratio: str = Field(serialization_alias="aspectRatio")
    seed: JsonValue = None
    negative_prompt: JsonValue = Field(None, serialization_alias="negativePrompt")


class Body(BaseModel):
    model: str
    prompt: str
    seconds: str
    size: str
    metadata: Metadata


def fields(spec: ModelSpec, payload: Payload) -> Body:
    values = with_defaults(spec, payload).values
    resolution = str(values.get("resolution", "720p"))
    ratio = str(values.get("aspect_ratio", "16:9"))
    return Body(
        model=spec.model_id,
        prompt=str(values.get("prompt", "")),
        seconds=str(values.get("duration", 8)),
        size=families_constants().sizes.get((resolution, ratio), "1280x720"),
        metadata=Metadata(
            resolution=resolution,
            aspect_ratio=ratio,
            seed=values.get("seed"),
            negative_prompt=values.get("negative_prompt") or None,
        ),
    )


class Veo(DownloadingFamily):
    tag = "veo"
    prefixes = ("veo",)

    @override
    def submit(
        self,
        client: ApiyiClient,
        spec: ModelSpec,
        payload: Payload,
        job: str,
    ) -> str:
        body = fields(spec, payload).model_dump(by_alias=True, exclude_none=True)
        frame = payload.get("first_frame_url")
        if frame:
            image = client.image_file(str(frame), _IMAGE)
            flat = {}
            for each_k_2, each_v_2 in body.items():
                if each_k_2 != "metadata":
                    flat[each_k_2] = each_v_2
            mapping = {}
            for each_k_3, each_v_3 in body["metadata"].items():
                if each_v_3 is not None:
                    mapping[each_k_3] = str(each_v_3)
            flat.update(
                mapping,
            )
            with image.open("rb") as handle:
                data = {}
                for each_k, each_v in flat.items():
                    data[each_k] = str(each_v)
                response = client.submit(
                    families_constants().videos,
                    data=data,
                    files={"input_reference": (image.name, handle)},
                )
        else:
            response = client.submit(families_constants().videos, json=body)
        task_id = parsed(response, VeoTask, apiyi_constants().provider).own_id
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
            f"{families_constants().videos}/{task_id}",
            refused_read,
        )
        task = parsed(response, VeoTask, apiyi_constants().provider)
        state = task.status.lower()
        if state == families_constants().completed:
            paths = families_constants()
            url = task.video_url or f"{_base()}{paths.videos}/{task_id}{paths.content}"
            return TaskState(state=TaskStatus.DONE, urls=[url])
        if state in PENDING:
            return TaskState(state=TaskStatus.PENDING)
        if state in FAILED:
            logger.info("apiyi veo %s %s: %s", task_id, state, task.failure)
            return TaskState(state=TaskStatus.FAILED, error=task.failure)
        msg = (
            f"{apiyi_constants().provider}: task {task_id} answered "
            f"status {task.status!r}"
        )
        raise ProviderUnavailableError(msg)

    @override
    def download(self, client: ApiyiClient, url: str, dest: Path) -> Path | None:
        if not (
            url.startswith(f"{_base()}{families_constants().videos}/")
            and url.endswith(families_constants().content)
        ):
            return None
        path = url.removeprefix(_base())
        for attempt in range(families_constants().content_tries):
            try:
                response = client.call(
                    "GET",
                    path,
                    refused_read,
                    timeout=settings.aigen.download_timeout_s,
                )
            except ProviderError:
                if attempt == families_constants().content_tries - 1:
                    raise
                time.sleep(families_constants().content_wait_s)
                continue
            dest.write_bytes(response.content)
            return dest
        return None


def _base() -> str:
    return settings.apiyi.base_url.rstrip("/")
