# Copyright (C) 2026 jpkrajewski

import json
import threading
from functools import lru_cache
from typing import Any, override
from urllib.parse import urlsplit
lazy from collections.abc import Mapping

from pydantic import BaseModel, Field
lazy import requests

from ofmhelpers.integrations.ai_providers.runninghub.constants import (
    runninghub_constants,
)
from ofmhelpers.integrations.ai_providers.schema import OutputKind
from ofmhelpers.integrations.outbound import FakeHandler, FakeReply, FakeRoute
from ofmhelpers.media import fake_media
from ofmhelpers.utils.sequence import IdSequence
lazy from ofmhelpers.integrations.ai_providers.catalog import catalog

FAKE_KEY = "fake-runninghub-key"


class TaskBody(BaseModel):
    task_id: str = Field(default="", serialization_alias="taskId")
    status: str = ""
    error_code: str = Field(default="", serialization_alias="errorCode")
    error_message: str = Field(default="", serialization_alias="errorMessage")
    results: list[dict[str, Any]] | None = None
    client_id: str = Field(default="", serialization_alias="clientId")
    prompt_tips: str = Field(default="", serialization_alias="promptTips")
    failed_reason: dict[str, Any] = Field(
        default_factory=dict,
        serialization_alias="failedReason",
    )
    usage: dict[str, Any] | None = None

    def reply(self) -> FakeReply:
        return FakeReply.json_body(self.model_dump(by_alias=True))


def _refused(code: int, message: str, task_id: str = "") -> FakeReply:
    return TaskBody(
        task_id=task_id,
        error_code=str(code),
        error_message=message,
    ).reply()


class FakeRunningHub:
    def __init__(self, polls_until_done: int = 2) -> None:
        self.polls_until_done = polls_until_done
        self.tasks: dict[str, dict[str, Any]] = {}
        self.submitted: list[tuple[str, dict[str, Any]]] = []
        self.refuse_next: tuple[int, str] | None = None
        self.fail_next: tuple[int, str] | None = None
        self.uploads: list[str] = []
        self._ids = IdSequence()
        self._lock = threading.Lock()

    def handle(self, request: requests.PreparedRequest) -> FakeReply:
        path = urlsplit(request.url or "").path
        authorized = request.headers.get("Authorization") == f"Bearer {FAKE_KEY}"
        if (
            not authorized
            and path == f"{runninghub_constants().fake_api}media/upload/binary"
        ):
            return FakeReply.json_body(
                {"code": 1, "msg": "ApiKey verification failed: API Key not found"},
            )
        if not authorized:
            raw = request.body
            body = json.loads(raw if isinstance(raw, (str, bytes)) and raw else b"{}")
            task_id = (
                str(body.get("taskId", ""))
                if path == f"{runninghub_constants().fake_api}query"
                else ""
            )
            return _refused(806, "APIKEY_USER_NOT_FOUND", task_id)
        if path == f"{runninghub_constants().fake_api}media/upload/binary":
            number = self._ids.take()
            with self._lock:
                self.uploads.append(str(number))
            return FakeReply.json_body(
                {
                    "code": 0,
                    "msg": "success",
                    "data": {
                        "type": "image",
                        "download_url": f"https://{runninghub_constants().files_host}/"
                        f"input/{number}?q-sign=x",
                        "filename": f"openapi/{number}",
                    },
                },
            )
        raw = request.body
        body = json.loads(raw if isinstance(raw, (str, bytes)) and raw else b"{}")
        if path == f"{runninghub_constants().fake_api}query":
            return self._query(str(body.get("taskId", "")))
        return self._submit(path.removeprefix(runninghub_constants().fake_api), body)

    def _submit(self, model: str, body: dict[str, Any]) -> FakeReply:
        with self._lock:
            refused, self.refuse_next = self.refuse_next, None
            self.submitted.append((model, body))
            if refused:
                return _refused(*refused)
            task_id = f"20{self._ids.take():017d}"
            failure, self.fail_next = self.fail_next, None
            self.tasks[task_id] = {"model": model, "polls": 0, "failure": failure}
        return TaskBody(task_id=task_id, status="QUEUED").reply()

    def _query(self, task_id: str) -> FakeReply:
        with self._lock:
            found = self.tasks.get(task_id)
            if found is None:
                return _refused(807, "APIKEY_TASK_NOT_FOUND", task_id)
            found["polls"] += 1
            done = found["polls"] > self.polls_until_done
        if not done:
            return TaskBody(task_id=task_id, status="RUNNING").reply()
        if found["failure"]:
            code, message = found["failure"]
            return TaskBody(
                task_id=task_id,
                status="FAILED",
                error_code=str(code),
                error_message=message,
            ).reply()
        suffix = "mp4" if _is_video(found["model"]) else "png"
        result = {
            "url": f"https://{runninghub_constants().files_host}/output/{task_id}.{suffix}",
        }
        usage = {"consumeMoney": "0.42", "consumeCoins": "0", "taskCostTime": "12"}
        return TaskBody(
            task_id=task_id,
            status="SUCCESS",
            results=[result | {"outputType": suffix}],
            usage=usage,
        ).reply()


def _is_video(model: str) -> bool:
    spec = catalog().get(f"runninghub:{model}")
    return spec is not None and spec.kind == OutputKind.VIDEO


@lru_cache(maxsize=1)
def fake_runninghub() -> FakeRunningHub:
    return FakeRunningHub()


class RunningHubFilesHandler(FakeHandler):
    @override
    def __call__(
        self,
        request: requests.PreparedRequest,
        _proxies: Mapping[str, str],
    ) -> FakeReply:
        if urlsplit(request.url or "").path.endswith(".mp4"):
            return FakeReply(
                body=fake_media.mp4(),
                headers={"Content-Type": "video/mp4"},
            )
        return FakeReply(
            body=fake_media.image(fmt="PNG"),
            headers={"Content-Type": "image/png"},
        )


class RunningHubApiHandler(FakeHandler):
    @override
    def __call__(
        self,
        request: requests.PreparedRequest,
        _proxies: Mapping[str, str],
    ) -> FakeReply:
        return fake_runninghub().handle(request)


def routes() -> list[FakeRoute]:
    return [
        FakeRoute(host=runninghub_constants().host, handler=RunningHubApiHandler()),
        FakeRoute(
            host=runninghub_constants().files_host,
            handler=RunningHubFilesHandler(),
        ),
    ]
