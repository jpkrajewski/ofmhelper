# Copyright (C) 2026 jpkrajewski
import logging
import mimetypes
from typing import Any, NoReturn
lazy from collections.abc import Mapping
lazy from pathlib import Path

lazy import requests

from ofmhelpers.config import settings
from ofmhelpers.integrations.ai_providers.elyum.constants import elyum_constants
from ofmhelpers.integrations.ai_providers.elyum.models import (
    PENDING,
    ElyumFile,
    ElyumGeneration,
    raise_for,
)
from ofmhelpers.integrations.ai_providers.errors import ProviderInputError
from ofmhelpers.integrations.ai_providers.http import bearer_session, call, parsed
from ofmhelpers.integrations.ai_providers.uploads import (
    memoized,
    reference_copy,
    upload_cache_key,
)

logger = logging.getLogger(__name__)

API = "/v1"


def idempotency_header(key: str) -> str:
    return elyum_constants().key_unsafe.sub("_", key)[: elyum_constants().key_max]


def _refused(response: requests.Response) -> NoReturn:
    raise_for(response.status_code, response.text[:2000])


def _takes(path: Path) -> bool:
    return path.suffix.lower() in elyum_constants().accepted_suffixes


class ElyumClient:
    def __init__(self, api_key: str) -> None:
        self.api_key = api_key
        self._base = settings.elyum.base_url.rstrip("/") + API
        self._http = bearer_session(api_key)

    def _call(
        self,
        method: str,
        path: str,
        headers: Mapping[str, str] | None = None,
        json: Mapping[str, Any] | None = None,
        files: Mapping[str, Any] | None = None,
    ) -> requests.Response:
        return call(
            self._http,
            elyum_constants().provider,
            _refused,
            method,
            f"{self._base}/{path}",
            timeout=settings.elyum.request_timeout_s,
            headers=headers,
            json=json,
            files=files,
        )

    def upload(self, path: Path, max_bytes: int | None = None) -> str:
        return memoized(
            upload_cache_key("elyum", self.api_key, path, max_bytes),
            settings.elyum.upload_cache_ttl_s,
            lambda: self._upload(path, max_bytes),
        )

    @staticmethod
    def _sendable(path: Path, max_bytes: int | None) -> Path:
        elyum = settings.elyum
        try:
            sent = reference_copy(
                path,
                "elyum",
                elyum.ref_image_limits.with_max_bytes(max_bytes),
                elyum.video_convert_timeout_s,
                _takes,
            )
        except (RuntimeError, OSError, ValueError) as exc:
            logger.warning("elyum: %s could not be prepared", path, exc_info=True)
            msg = f"Could not prepare {path.name} for {elyum_constants().provider}"
            raise ProviderInputError(msg) from exc
        if not _takes(sent):
            msg = (
                f"{elyum_constants().provider} takes PNG/JPG/WebP images, "
                "MP4/MOV/WebM video and "
                f"MP3/WAV audio -- not {path.name}"
            )
            raise ProviderInputError(msg)
        most = elyum.max_file_bytes
        if sent.stat().st_size > most:
            msg = (
                f"{path.name} is "
                f"over {elyum_constants().provider}'s {most // 1_000_000} MB a file"
            )
            raise ProviderInputError(msg)
        return sent

    def _upload(self, path: Path, max_bytes: int | None) -> str:
        sent = self._sendable(path, max_bytes)
        content_type = mimetypes.guess_type(sent.name)[0] or "application/octet-stream"
        with sent.open("rb") as fh:
            response = self._call(
                "POST",
                "files",
                files={"file": (sent.name, fh, content_type)},
            )
        file_id = parsed(
            response,
            ElyumFile,
            elyum_constants().provider,
            "upload answer",
        ).id
        logger.info("elyum upload %s -> %s", path.name, file_id)
        return file_id

    def create(self, body: dict[str, Any], idempotency_key: str) -> ElyumGeneration:
        response = self._call(
            "POST",
            "generations",
            json=body,
            headers={"Idempotency-Key": idempotency_header(idempotency_key)},
        )
        generation = parsed(response, ElyumGeneration, elyum_constants().provider)
        logger.info(
            "elyum %s generation %s %s (job %s)",
            body.get("model"),
            generation.id,
            generation.status,
            idempotency_key,
        )
        return generation

    def get(self, generation_id: str) -> ElyumGeneration:
        response = self._call("GET", f"generations/{generation_id}")
        generation = parsed(response, ElyumGeneration, elyum_constants().provider)
        if generation.status not in PENDING and generation.usage is not None:
            logger.info(
                "elyum generation %s %s: $%s %s",
                generation_id,
                generation.status,
                generation.usage.usd,
                generation.usage.billed,
            )
        return generation
