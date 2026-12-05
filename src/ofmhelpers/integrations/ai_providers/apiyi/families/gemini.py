# Copyright (C) 2026 jpkrajewski

from typing import Any, override

from pydantic import Field

from ofmhelpers.config import settings
from ofmhelpers.config.types import ImageLimits
from ofmhelpers.integrations.ai_providers.apiyi.constants import apiyi_constants
from ofmhelpers.integrations.ai_providers.apiyi.families.constants import (
    families_constants,
)
from ofmhelpers.integrations.ai_providers.apiyi.families.sync import Made, SyncImages
from ofmhelpers.integrations.ai_providers.errors import ProviderGenerationError
from ofmhelpers.integrations.ai_providers.http import Lenient, parsed
lazy from ofmhelpers.integrations.ai_providers.apiyi.client import ApiyiClient
lazy from ofmhelpers.integrations.ai_providers.apiyi.models import Text
lazy from ofmhelpers.integrations.ai_providers.spec import ModelSpec, Payload


class GeminiInline(Lenient):
    mime_type: Text = Field(default="", alias="mimeType")
    data: Text = ""


class GeminiPart(Lenient):
    text: str | None = None
    inline_data: GeminiInline | None = Field(default=None, alias="inlineData")


class GeminiContent(Lenient):
    parts: list[GeminiPart] | None = None


class GeminiCandidate(Lenient):
    content: GeminiContent | None = None
    finish_reason: Text = Field(default="", alias="finishReason")
    finish_message: Text = Field(default="", alias="finishMessage")


class GeminiFeedback(Lenient):
    block_reason: Text = Field(default="", alias="blockReason")


class GeminiAnswer(Lenient):
    candidates: list[GeminiCandidate] | None = None
    prompt_feedback: GeminiFeedback | None = Field(default=None, alias="promptFeedback")

    def _parts(self) -> list[GeminiPart]:
        parts_2: list[GeminiPart] = []
        for candidate in self.candidates or []:
            parts_2.extend(
                (candidate.content.parts if candidate.content else None) or [],
            )
        return parts_2

    def image(self) -> GeminiInline | None:
        found = []
        for part in self._parts():
            if part.inline_data and part.inline_data.data:
                found.append(part.inline_data)
        return found[-1] if found else None

    def refusal(self) -> str:
        if self.prompt_feedback and self.prompt_feedback.block_reason:
            return (
                f"{apiyi_constants().provider}: flagged by moderation: input blocked "
                f"({self.prompt_feedback.block_reason})"
            )
        reasons = []
        for candidate in self.candidates or []:
            if candidate.finish_reason:
                reasons.append(candidate.finish_reason)
        said = " ".join(p.text for p in self._parts() if p.text).strip()
        reason = reasons[-1] if reasons else ""
        if reason and reason not in ("STOP", "MAX_TOKENS", "NO_IMAGE"):
            return (
                f"{apiyi_constants().provider}: flagged by "
                f"moderation: {reason} {said[:200]}".strip()
            )
        if said:
            return (
                f"{apiyi_constants().provider}: answered text, no image: {said[:300]}"
            )
        return f"{apiyi_constants().provider}: no image ({reason or 'empty answer'})"


class Gemini(SyncImages):
    prefixes = ("gemini", "nano-banana")

    @override
    def make(self, client: ApiyiClient, spec: ModelSpec, payload: Payload) -> Made:
        refs = payload.get("image_urls") or []
        images = refs if isinstance(refs, list) else [refs]
        each = min(
            families_constants().max_image_bytes,
            families_constants().max_request_image_bytes // max(len(images), 1),
        )
        limits = ImageLimits(max_bytes=each, max_side=families_constants().max_side)
        parts: list[dict[str, Any]] = [{"text": str(payload.get("prompt", ""))}]
        for ref in images:
            sent = client.inline(str(ref), limits)
            parts.append({"inlineData": {"mimeType": sent.mime, "data": sent.data}})
        image_config: dict[str, Any] = {}
        ratio = payload.get("aspect_ratio")
        if ratio and ratio != families_constants().auto:
            image_config["aspectRatio"] = ratio
        if payload.get("resolution"):
            image_config["imageSize"] = payload["resolution"]
        body = {
            "contents": [{"role": "user", "parts": parts}],
            "generationConfig": {
                "responseModalities": ["IMAGE"],
                **({"imageConfig": image_config} if image_config else {}),
            },
        }
        response = client.submit(
            f"/v1beta/models/{spec.model_id}:generateContent",
            json=body,
            timeout=settings.apiyi.image_timeout_s,
        )
        answer = parsed(response, GeminiAnswer, apiyi_constants().provider)
        image = answer.image()
        if image is None:
            raise ProviderGenerationError(answer.refusal())
        return Made(images=[(image.mime_type or "image/png", image.data)])
