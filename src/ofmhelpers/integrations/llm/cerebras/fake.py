# Copyright (C) 2026 jpkrajewski

from functools import lru_cache

from ofmhelpers.integrations.llm.cerebras.constants import cerebras_constants
from ofmhelpers.integrations.llm.chat_completions_fake import FakeChatCompletions


@lru_cache(maxsize=1)
def fake_cerebras() -> FakeChatCompletions:
    return FakeChatCompletions(
        cerebras_constants().host,
        cerebras_constants().fake_key,
        cerebras_constants().models,
        max_images=2,
    )
