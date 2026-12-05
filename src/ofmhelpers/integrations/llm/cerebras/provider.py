# Copyright (C) 2026 jpkrajewski

from typing import override

lazy import httpx

from ofmhelpers.config import settings
from ofmhelpers.integrations.llm.chat_completions import ChatCompletionsLLM
from ofmhelpers.integrations.llm.models import LLMType
lazy from ofmhelpers.integrations.llm.cerebras.fake import fake_cerebras


class CerebrasLLM(ChatCompletionsLLM):
    name = LLMType.CEREBRAS
    label = "Cerebras"
    base_url = "https://api.cerebras.ai/v1"
    max_images = 2

    @classmethod
    @override
    def default_key(cls) -> str | None:
        key = settings.llm.cerebras_api_key
        return key.get_secret_value() if key else None

    @classmethod
    @override
    def default_model(cls) -> str:
        return settings.llm.cerebras_model

    @classmethod
    @override
    def fake_transport(cls) -> httpx.BaseTransport:
        return fake_cerebras().transport()
