# Copyright (C) 2026 jpkrajewski

from ofmhelpers.features.account.stacked_keys import StackedKeys
from ofmhelpers.features.chatting.fanvue_tokens import FanvueTokens
from ofmhelpers.integrations.fanvue import FanvueSource
from ofmhelpers.integrations.stacked.source import StackedSource
lazy from ofmhelpers.db.chats.schema import ChatPlatform
lazy from ofmhelpers.integrations.chat_source import ChatSource


def _all() -> list[ChatSource]:
    return [
        StackedSource(StackedKeys()),
        FanvueSource(FanvueTokens()),
    ]


def platforms() -> list[ChatPlatform]:
    platforms_2: list[ChatPlatform] = []
    for source in _all():
        platforms_2.append(source.platform)
    return platforms_2


def source_for(platform: ChatPlatform) -> ChatSource | None:
    return next((source for source in _all() if source.platform == platform), None)


def configured_sources() -> list[ChatSource]:
    sources: list[ChatSource] = []
    for source in _all():
        if source.configured():
            sources.append(source)
    return sources
