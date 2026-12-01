# Copyright (C) 2026 jpkrajewski

from types import MappingProxyType
from typing import Any, ClassVar, override
lazy from collections.abc import Mapping

lazy import httpx

from ofmhelpers.config import settings
from ofmhelpers.integrations.llm.chat_completions import ChatCompletionsLLM
from ofmhelpers.integrations.llm.models import LLMType
lazy from ofmhelpers.integrations.llm.groq.fake import fake_groq


class GroqLLM(ChatCompletionsLLM):
    name = LLMType.GROQ
    label = "Groq"
    base_url = "https://api.groq.com/openai/v1"
    max_images = 3
    extra_body: ClassVar[Mapping[str, Any]] = MappingProxyType(
        {"reasoning_effort": "none"},
    )

    @classmethod
    @override
    def default_key(cls) -> str | None:
        key = settings.llm.groq_api_key
        return key.get_secret_value() if key else None

    @classmethod
    @override
    def default_model(cls) -> str:
        return settings.llm.groq_model

    @classmethod
    @override
    def fake_transport(cls) -> httpx.BaseTransport:
        return fake_groq().transport()
