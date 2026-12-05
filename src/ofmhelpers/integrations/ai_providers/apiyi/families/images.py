# Copyright (C) 2026 jpkrajewski

from typing import override

from pydantic import Field

from ofmhelpers.config import settings
from ofmhelpers.config.types import ImageLimits
from ofmhelpers.integrations.ai_providers.apiyi.constants import apiyi_constants
from ofmhelpers.integrations.ai_providers.apiyi.families.constants import (
    families_constants,
)
from ofmhelpers.integrations.ai_providers.apiyi.families.dashscope import with_defaults
from ofmhelpers.integrations.ai_providers.apiyi.families.sync import Made, SyncImages
from ofmhelpers.integrations.ai_providers.errors import ProviderUnavailableError
from ofmhelpers.integrations.ai_providers.http import Lenient, parsed
lazy from ofmhelpers.integrations.ai_providers.apiyi.client import ApiyiClient
lazy from ofmhelpers.integrations.ai_providers.apiyi.models import Text
lazy from ofmhelpers.integrations.ai_providers.spec import Fields, ModelSpec, Payload


class ImageDatum(Lenient):
    url: str | None = None
    b64_json: Text = ""


class ImagesAnswer(Lenient):
    data: list[ImageDatum] = Field(default_factory=list)

    def made(self) -> Made:
        urls = []
        for data_item in self.data:
            if data_item.url and not data_item.b64_json:
                urls.append(data_item.url)
        images = []
        for each_d in self.data:
            if each_d.b64_json:
                images.append(("image/png", each_d.b64_json))
        if not urls and not images:
            msg = f"{apiyi_constants().provider}: the image answer held no image"
            raise ProviderUnavailableError(msg, maybe_made=False)
        return Made(urls=urls, images=images)


def _refs(payload: Payload) -> list[str]:
    refs = payload.get(families_constants().images) or []
    strs: list[str] = []
    for ref in refs if isinstance(refs, list) else [refs]:
        if ref:
            strs.append(str(ref))
    return strs


def _api_fields(spec: ModelSpec, payload: Payload) -> Fields:
    values = with_defaults(spec, payload)
    mapping = {}
    for k, v in values.values.items():
        if k not in families_constants().ours:
            mapping[k] = v
    return Fields(
        values={
            "model": spec.model_id,
            **mapping,
        },
    )


class GptImage(SyncImages):
    prefixes = ("gpt-image",)
    _LIMITS = ImageLimits(max_bytes=10 * 1000 * 1000, max_side=8000)

    @override
    def make(self, client: ApiyiClient, spec: ModelSpec, payload: Payload) -> Made:
        official = not spec.model_id.endswith(("-all", "-vip"))
        fields = _api_fields(spec, payload).values
        if not official:
            fields["response_format"] = "b64_json"
        timeout = settings.apiyi.image_timeout_s
        refs = _refs(payload)
        if not refs:
            response = client.submit(
                families_constants().generations,
                json=fields,
                timeout=timeout,
            )
            return parsed(response, ImagesAnswer, apiyi_constants().provider).made()
        name = "image[]" if official else "image"
        paths = []
        for ref in refs:
            paths.append(client.image_file(ref, self._LIMITS))
        handles = []
        for path in paths:
            handles.append(path.open("rb"))
        try:
            files = []
            for each_p, h in zip(paths, handles, strict=True):
                files.append((name, (each_p.name, h)))
            data = {}
            for k, v in fields.items():
                data[k] = str(v)
            response = client.submit(
                families_constants().edits,
                data=data,
                files=files,
                timeout=timeout,
            )
        finally:
            for handle in handles:
                handle.close()
        return parsed(response, ImagesAnswer, apiyi_constants().provider).made()


class Seedream(SyncImages):
    prefixes = ("seedream",)
    _TOTAL_BYTES = 6 * 1000 * 1000

    @override
    def make(self, client: ApiyiClient, spec: ModelSpec, payload: Payload) -> Made:
        body = {
            **_api_fields(spec, payload).values,
            "response_format": "url",
            "watermark": False,
        }
        refs = _refs(payload)
        if refs:
            each = max(self._TOTAL_BYTES // len(refs), 500_000)
            limits = ImageLimits(max_bytes=each, max_side=4096)
            data_url_results = []
            for ref in refs:
                data_url_results.append(client.data_url(ref, limits))
            body["image"] = data_url_results
        response = client.submit(
            families_constants().generations,
            json=body,
            timeout=settings.apiyi.image_timeout_s,
        )
        return parsed(response, ImagesAnswer, apiyi_constants().provider).made()


class Flux(SyncImages):
    prefixes = ("flux",)
    _LIMITS = ImageLimits(max_bytes=20 * 1000 * 1000, max_side=1920)

    @override
    def make(self, client: ApiyiClient, spec: ModelSpec, payload: Payload) -> Made:
        fields = _api_fields(spec, payload).values
        refs = _refs(payload)
        if refs:
            fields.pop("size", None)
            ratio = payload.get("aspect_ratio")
            if ratio:
                fields["aspect_ratio"] = ratio
            for n, ref in enumerate(refs, start=1):
                key = "input_image" if n == 1 else f"input_image_{n}"
                fields[key] = client.data_url(ref, self._LIMITS)
        response = client.submit(
            families_constants().generations,
            json=fields,
            timeout=settings.apiyi.image_timeout_s,
        )
        return parsed(response, ImagesAnswer, apiyi_constants().provider).made()
