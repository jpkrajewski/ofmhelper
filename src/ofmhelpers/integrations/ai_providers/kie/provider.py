# Copyright (C) 2026 jpkrajewski

from typing import override
lazy from collections.abc import Mapping
lazy from pathlib import Path

from ofmhelpers.config import settings
from ofmhelpers.db.documents.jobs import TaskStatus
from ofmhelpers.integrations.ai_providers import self_heal
from ofmhelpers.integrations.ai_providers.base import CallbackProvider, TaskState
from ofmhelpers.integrations.ai_providers.constants import ProviderType
from ofmhelpers.integrations.ai_providers.errors import ProviderUnavailableError
from ofmhelpers.integrations.ai_providers.kie import callback
from ofmhelpers.integrations.ai_providers.kie.client import KieAIClient
from ofmhelpers.integrations.ai_providers.kie.models import FAIL, SUCCESS, KieRecord
lazy from ofmhelpers.integrations.ai_providers.spec import ModelSpec, Payload


class KieProvider(CallbackProvider):
    name = ProviderType.KIE
    label = "kie.ai"

    def __init__(self, api_key: str) -> None:
        super().__init__(api_key)
        self.client = KieAIClient.from_env(api_key)

    @classmethod
    @override
    def default_key(cls) -> str | None:
        return settings.web.kie_ai_api_key_admin

    @override
    def upload(self, path: Path, max_bytes: int | None = None) -> str:
        return self.client.upload_local_file(str(path), max_bytes=max_bytes)

    @override
    def submit(self, spec: ModelSpec, payload: Payload, idempotency_key: str) -> str:
        return self.client.create_task(
            spec.model_id,
            payload,
            job_id=idempotency_key,
            callback_url=self.callback_url(idempotency_key),
        )

    @override
    def callback_url(self, job_key: str) -> str:
        return self_heal.callback_url(self.name, job_key)

    @classmethod
    @override
    def callback_task_id(cls, raw: bytes, headers: Mapping[str, str]) -> str | None:
        return callback.task_id(raw, headers)

    @classmethod
    @override
    def callback_signed(cls) -> bool:
        return settings.kieai.webhook_hmac_key is not None

    @override
    def status(self, task_id: str) -> TaskState:
        record = self.client.get_task(task_id)
        if record.state == SUCCESS:
            return TaskState(
                state=TaskStatus.DONE,
                urls=self._result_urls(record),
                cost_usd=(
                    record.credits * settings.web.kie_usd_per_credit
                    if record.credits is not None
                    else None
                ),
            )
        if record.state == FAIL:
            return TaskState(state=TaskStatus.FAILED, error=record.fail_msg)
        return TaskState(state=TaskStatus.PENDING)

    @staticmethod
    def _result_urls(record: KieRecord) -> list[str]:
        try:
            return record.result_urls
        except (ValueError, AttributeError, TypeError) as exc:
            msg = f"kie.ai: unreadable result of task {record.task_id}"
            raise ProviderUnavailableError(msg) from exc
