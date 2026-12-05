# Copyright (C) 2026 jpkrajewski

import base64
import logging
import secrets
from abc import abstractmethod
from pathlib import Path
from typing import override

from pydantic import BaseModel, Field

from ofmhelpers.config import settings
from ofmhelpers.db.documents.jobs import TaskStatus
from ofmhelpers.integrations.ai_providers.apiyi.client import ApiyiClient, local_path
from ofmhelpers.integrations.ai_providers.apiyi.constants import apiyi_constants
from ofmhelpers.integrations.ai_providers.apiyi.families import DownloadingFamily
from ofmhelpers.integrations.ai_providers.apiyi.families.constants import (
    families_constants,
)
from ofmhelpers.integrations.ai_providers.base import TaskState
from ofmhelpers.integrations.ai_providers.errors import ProviderUnavailableError
lazy from ofmhelpers.integrations.ai_providers.spec import ModelSpec, Payload

logger = logging.getLogger(__name__)


class Made(BaseModel):
    urls: list[str] = Field(default_factory=list)
    images: list[tuple[str, str]] = Field(default_factory=list)


class Recorded(BaseModel):
    results: list[str]


def _results_dir() -> Path:
    return Path(settings.aigen.out_dir) / "apiyi" / "results"


def _strip_data_url(data: str) -> str:
    return data.split(",", 1)[1] if data.startswith("data:") else data


class SyncImages(DownloadingFamily):
    tag = "img"

    @abstractmethod
    def make(self, client: ApiyiClient, spec: ModelSpec, payload: Payload) -> Made: ...

    @override
    def submit(
        self,
        client: ApiyiClient,
        spec: ModelSpec,
        payload: Payload,
        job: str,
    ) -> str:
        made = self.make(client, spec, payload)
        own = secrets.token_hex(12)
        folder = _results_dir()
        folder.mkdir(parents=True, exist_ok=True)
        results = list(made.urls)
        for n, (mime, data) in enumerate(made.images):
            path = folder / f"{own}-{n}{families_constants().suffix.get(mime, '.png')}"
            path.write_bytes(base64.b64decode(_strip_data_url(data)))
            results.append(f"{apiyi_constants().local}{path}")
        if not results:
            msg = (
                f"{apiyi_constants().provider}: {spec.model_id} answered without an "
                "image"
            )
            raise ProviderUnavailableError(msg, maybe_made=False)
        (folder / f"{own}.json").write_text(Recorded(results=results).model_dump_json())
        logger.info(
            "apiyi %s made %s image(s) as %s (job %s)",
            spec.model_id,
            len(results),
            own,
            job,
        )
        return own

    @override
    def status(self, client: ApiyiClient, task_id: str) -> TaskState:
        record = _results_dir() / f"{task_id}.json"
        if not record.is_file():
            return TaskState(
                state=TaskStatus.FAILED,
                error=f"{apiyi_constants().provider}: result {task_id} is gone",
            )
        results = Recorded.model_validate_json(record.read_text()).results
        return TaskState(state=TaskStatus.DONE, urls=results)

    @override
    def download(self, client: ApiyiClient, url: str, dest: Path) -> Path | None:
        path = local_path(url)
        if path is None:
            return None
        if not path.is_file():
            msg = f"{apiyi_constants().provider}: {path.name} is gone from this server"
            raise ProviderUnavailableError(msg)
        dest.write_bytes(path.read_bytes())
        return dest
