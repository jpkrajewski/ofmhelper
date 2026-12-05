# Copyright (C) 2026 jpkrajewski

from functools import lru_cache

from ofmhelpers.integrations.llm.chat_completions_fake import FakeChatCompletions
from ofmhelpers.integrations.llm.groq.constants import groq_constants


@lru_cache(maxsize=1)
def fake_groq() -> FakeChatCompletions:
    return FakeChatCompletions(
        groq_constants().host,
        groq_constants().fake_key,
        groq_constants().models,
        max_images=3,
    )
