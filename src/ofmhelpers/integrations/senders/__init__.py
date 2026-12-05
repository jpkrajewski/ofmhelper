# Copyright (C) 2026 jpkrajewski

from functools import lru_cache
from types import MappingProxyType

from ofmhelpers.integrations.senders.base import Sender
from ofmhelpers.integrations.senders.errors import SendError
from ofmhelpers.integrations.senders.telegram import TelegramSender


@lru_cache(maxsize=1)
def senders() -> MappingProxyType[str, Sender]:
    found: list[Sender] = [TelegramSender()]
    mapping = {}
    for found_item in found:
        mapping[found_item.name] = found_item
    return MappingProxyType(mapping)


__all__ = ["SendError", "Sender", "senders"]
