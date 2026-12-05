# Copyright (C) 2026 jpkrajewski

import json
import re
import threading
from functools import lru_cache
from typing import Any, override
from urllib.parse import urlsplit
lazy from collections.abc import Mapping

import requests

from ofmhelpers.integrations.ai_providers.elyum.constants import elyum_constants
from ofmhelpers.integrations.ai_providers.schema import OutputKind
from ofmhelpers.integrations.outbound import FakeHandler, FakeReply, FakeRoute
from ofmhelpers.media import fake_media
from ofmhelpers.utils.sequence import IdSequence
lazy from ofmhelpers.integrations.ai_providers.catalog import catalog

FAKE_KEY = "ek_live_fake-elyum-key"
_FILENAME = re.compile(rb'filename="([^"]+)"')


def error(status: int, code: str, message: str) -> FakeReply:
    return FakeReply.json_body(
        {
            "error": {
                "code": code,
                "message": message,
                "param": None,
                "fix": None,
                "retryable": status in (429, 503),
                "retry_after": None,
                "request_id": "req_fake",
                "docs_url": "https://elyum.ai/open/docs#error-codes",
            },
        },
        status=status,
    )


class FakeElyum:
    def __init__(self, polls_until_done: int = 2) -> None:
        self.polls_until_done = polls_until_done
        self.generations: dict[str, dict[str, Any]] = {}
        self.by_key: dict[str, str] = {}
        self.created: list[tuple[dict[str, Any], str]] = []
        self.refuse_next: tuple[int, str, str] | None = None
        self.fail_next: tuple[str, str] | None = None
        self.lose_next = False
        self.uploads: list[str] = []
        self._ids = IdSequence()
        self._lock = threading.Lock()

    def handle(self, request: requests.PreparedRequest) -> FakeReply:
        if request.headers.get("Authorization") != f"Bearer {FAKE_KEY}":
            return error(
                401,
                "auth",
                "Send an API key: Authorization: Bearer ek_live_…",
            )
        path = urlsplit(request.url or "").path
        if request.method == "POST" and path == elyum_constants().files:
            return self._upload(request)
        if request.method == "POST" and path == elyum_constants().generations:
            raw = request.body
            body = json.loads(raw if isinstance(raw, (str, bytes)) and raw else b"{}")
            return self._create(body, str(request.headers.get("Idempotency-Key", "")))
        if request.method == "GET" and path.startswith(
            f"{elyum_constants().generations}/",
        ):
            return self._get(path.removeprefix(f"{elyum_constants().generations}/"))
        return error(404, "not_found", f"No route {request.method} {path}")

    def _upload(self, request: requests.PreparedRequest) -> FakeReply:
        raw = request.body if isinstance(request.body, bytes) else b""
        found = _FILENAME.search(raw)
        name = found.group(1).decode() if found else "upload"
        with self._lock:
            number = self._ids.take()
            self.uploads.append(name)
        return FakeReply.json_body(
            {
                "id": f"file_{number:06d}",
                "object": "file",
                "type": "video"
                if name.endswith((".mp4", ".mov", ".webm"))
                else "image",
                "bytes": len(raw),
                "name": name,
            },
            status=201,
        )

    def _create(self, body: dict[str, Any], key: str) -> FakeReply:
        with self._lock:
            if key and key in self.by_key:
                found = self.generations[self.by_key[key]]
                reply = self._generation(found["id"], "queued")
                reply.headers["Idempotent-Replayed"] = "true"
                return reply
            refused, self.refuse_next = self.refuse_next, None
            self.created.append((body, key))
            if refused:
                return error(*refused)
            generation_id = f"g_{self._ids.take():06d}"
            failure, self.fail_next = self.fail_next, None
            self.generations[generation_id] = {
                "id": generation_id,
                "model": str(body.get("model", "")),
                "polls": 0,
                "failure": failure,
            }
            if key:
                self.by_key[key] = generation_id
            lost, self.lose_next = self.lose_next, False
        if lost:
            msg = "fake: the answer was lost"
            raise requests.ReadTimeout(msg)
        return self._generation(generation_id, "queued", status=202)

    def _get(self, generation_id: str) -> FakeReply:
        with self._lock:
            found = self.generations.get(generation_id)
            if found is None:
                return error(404, "not_found", f"No generation {generation_id}")
            found["polls"] += 1
            done = found["polls"] > self.polls_until_done
        if not done:
            return self._generation(generation_id, "running")
        if found["failure"]:
            code, message = found["failure"]
            return self._generation(
                generation_id,
                "failed",
                error={"code": code, "message": message},
            )
        suffix = "mp4" if _is_video(found["model"]) else "png"
        output = {
            "index": 0,
            "url": f"https://{elyum_constants().files_host}/output/{generation_id}.{suffix}",
            "type": "video" if suffix == "mp4" else "image",
        }
        return self._generation(
            generation_id,
            "succeeded",
            outputs=[output],
            usage={"usd": 1.58, "billed": "charged"},
        )

    @staticmethod
    def _generation(  # noqa: PLR0913, PLR0917
        generation_id: str,
        state: str,
        status: int = 200,
        outputs: list[dict[str, Any]] | None = None,
        usage: dict[str, Any] | None = None,
        error: dict[str, str] | None = None,
    ) -> FakeReply:
        return FakeReply.json_body(
            {
                "id": generation_id,
                "object": "generation",
                "status": state,
                "delivery": "final",
                "outputs": outputs or [],
                "usage": usage,
                "error": error,
            },
            status=status,
        )


def _is_video(model: str) -> bool:
    spec = catalog().get(f"elyum:{model}")
    return spec is not None and spec.kind == OutputKind.VIDEO


@lru_cache(maxsize=1)
def fake_elyum() -> FakeElyum:
    return FakeElyum()


class ElyumFilesHandler(FakeHandler):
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


class ElyumApiHandler(FakeHandler):
    @override
    def __call__(
        self,
        request: requests.PreparedRequest,
        _proxies: Mapping[str, str],
    ) -> FakeReply:
        return fake_elyum().handle(request)


def routes() -> list[FakeRoute]:
    return [
        FakeRoute(host=elyum_constants().host, handler=ElyumApiHandler()),
        FakeRoute(host=elyum_constants().files_host, handler=ElyumFilesHandler()),
    ]
