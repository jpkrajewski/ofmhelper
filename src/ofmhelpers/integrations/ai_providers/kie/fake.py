# Copyright (C) 2026 jpkrajewski

import json
import threading
from functools import lru_cache
from typing import Any, override
from urllib.parse import parse_qs, urlsplit
lazy from collections.abc import Mapping

lazy import requests

from ofmhelpers.config import settings
from ofmhelpers.integrations.ai_providers.kie.constants import kie_constants
from ofmhelpers.integrations.outbound import FakeHandler, FakeReply, FakeRoute
from ofmhelpers.media import fake_media
from ofmhelpers.utils.sequence import IdSequence
lazy from ofmhelpers.integrations.ai_providers.catalog import catalog

FAKE_KEY = "fake-kie-key"
_DENIED = {"code": 401, "msg": "You do not have access permissions"}


class FakeKie:
    def __init__(self, polls_until_done: int = 2) -> None:
        self.polls_until_done = polls_until_done
        self.tasks: dict[str, dict[str, Any]] = {}
        self.created: list[str] = []
        self._ids = IdSequence()
        self._lock = threading.Lock()

    @staticmethod
    def _authorised(request: requests.PreparedRequest) -> bool:
        return request.headers.get("Authorization") == f"Bearer {FAKE_KEY}"

    def upload(self, request: requests.PreparedRequest) -> FakeReply:
        if not self._authorised(request):
            return FakeReply.json_body({"success": False, **_DENIED})
        number = self._ids.take()
        return FakeReply.json_body(
            {
                "success": True,
                "code": 200,
                "msg": "File uploaded successfully",
                "data": {
                    "downloadUrl": f"https://{kie_constants().result_host}/uploads/{number}",
                },
            },
        )

    def create(self, request: requests.PreparedRequest) -> FakeReply:
        if not self._authorised(request):
            return FakeReply.json_body(_DENIED)
        body = request.body if isinstance(request.body, (str, bytes)) else b"{}"
        model = json.loads(body or b"{}").get("model", "")
        with self._lock:
            task_id = f"fake-task-{self._ids.take():06d}"
            self.tasks[task_id] = {"model": model, "polls": 0}
            self.created.append(task_id)
        return FakeReply.json_body(
            {"code": 200, "msg": "success", "data": {"taskId": task_id}},
        )

    def record(self, request: requests.PreparedRequest) -> FakeReply:
        if not self._authorised(request):
            return FakeReply.json_body(_DENIED)
        task_id = parse_qs(urlsplit(request.url or "").query).get("taskId", [""])[0]
        task = self.tasks.get(task_id)
        if task is None:
            return FakeReply.json_body({"code": 422, "msg": "recordInfo is null"})
        with self._lock:
            task["polls"] += 1
            done = task["polls"] > self.polls_until_done
        data = {"taskId": task_id, "model": task["model"], "state": "generating"}
        if done:
            ext = "mp4" if _kind(task["model"]) == "video" else "png"
            data |= {
                "state": "success",
                "resultJson": json.dumps(
                    {
                        "resultUrls": [
                            f"https://{kie_constants().result_host}/results/{task_id}.{ext}",
                        ],
                    },
                ),
                "creditsConsumed": 12.5,
                "costTime": 1200,
            }
        return FakeReply.json_body({"code": 200, "msg": "success", "data": data})

    def handle(self, request: requests.PreparedRequest) -> FakeReply:
        path = urlsplit(request.url or "").path
        if path.endswith("/createTask") and request.method == "POST":
            return self.create(request)
        if path.endswith("/recordInfo"):
            return self.record(request)
        if path.endswith("/api/file-stream-upload") and request.method == "POST":
            return self.upload(request)
        return FakeReply.json_body({"code": 404, "msg": "Not Found"}, status=404)


class KieFilesHandler(FakeHandler):
    @override
    def __call__(
        self,
        request: requests.PreparedRequest,
        _proxies: Mapping[str, str],
    ) -> FakeReply:
        path = urlsplit(request.url or "").path
        if path.endswith(".mp4"):
            return FakeReply(
                body=fake_media.mp4(),
                headers={"Content-Type": "video/mp4"},
            )
        return FakeReply(
            body=fake_media.image(fmt="PNG"),
            headers={"Content-Type": "image/png"},
        )


def _kind(model: str) -> str:
    spec = catalog().get(f"kie:{model}")
    return spec.kind if spec else "image"


@lru_cache(maxsize=1)
def fake_kie() -> FakeKie:
    return FakeKie()


class KieApiHandler(FakeHandler):
    @override
    def __call__(
        self,
        request: requests.PreparedRequest,
        _proxies: Mapping[str, str],
    ) -> FakeReply:
        return fake_kie().handle(request)


def routes() -> list[FakeRoute]:
    kieai = settings.kieai
    hosts = {urlsplit(kieai.jobs_base).hostname, urlsplit(kieai.upload_base).hostname}
    return [
        *(FakeRoute(host=host, handler=KieApiHandler()) for host in hosts if host),
        FakeRoute(host=kie_constants().result_host, handler=KieFilesHandler()),
    ]
