# Copyright (C) 2026 jpkrajewski

from types import MappingProxyType

from ofmhelpers.integrations.llm.base import LLMProvider, default_for
from ofmhelpers.integrations.llm.cerebras.provider import CerebrasLLM
from ofmhelpers.integrations.llm.errors import LLMConfigError
from ofmhelpers.integrations.llm.gemini.provider import GeminiLLM
from ofmhelpers.integrations.llm.groq.provider import GroqLLM
from ofmhelpers.integrations.llm.models import LLMType, LLMUse


class LLMFactory:
    def classes(self) -> MappingProxyType[str, type[LLMProvider]]:
        return MappingProxyType(
            {
                LLMType.CEREBRAS: CerebrasLLM,
                LLMType.GEMINI: GeminiLLM,
                LLMType.GROQ: GroqLLM,
            },
        )

    def names(self) -> list[str]:
        return list(self.classes())

    def llm_class(self, name: str) -> type[LLMProvider]:
        try:
            return self.classes()[name]
        except KeyError:
            msg = f"Unknown language-model provider: {name}"
            raise LLMConfigError(msg) from None

    def create(
        self,
        use: LLMUse = LLMUse.CHAT,
        *,
        provider: str | None = None,
        api_key: str | None = None,
        model: str | None = None,
    ) -> LLMProvider:
        name, _, named_model = (provider or default_for(use)).partition(":")
        cls = self.llm_class(name.strip().lower())
        key = api_key or cls.default_key()
        if not key:
            msg = f"{cls.label}: no API key configured"
            raise LLMConfigError(msg)
        return cls(key, model or named_model.strip() or cls.default_model())
