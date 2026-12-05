# Copyright (C) 2026 jpkrajewski

from functools import lru_cache
from types import MappingProxyType

from ofmhelpers.db.users.schema import Identity
from ofmhelpers.integrations.signin.apple import Apple
from ofmhelpers.integrations.signin.base import Provider, TokenReply
from ofmhelpers.integrations.signin.errors import SignInError
from ofmhelpers.integrations.signin.google import Google
from ofmhelpers.integrations.signin.owner import Owner


@lru_cache(maxsize=1)
def providers() -> MappingProxyType[str, Provider]:
    found: list[Provider] = [Google(), Apple(), Owner()]
    mapping = {}
    for found_item in found:
        mapping[found_item.name] = found_item
    return MappingProxyType(mapping)


def configured() -> list[Provider]:
    items: list[Provider] = []
    for provider in providers().values():
        if provider.configured():
            items.append(provider)
    return items


def linkable() -> list[Provider]:
    items: list[Provider] = []
    for provider in configured():
        if provider.linkable:
            items.append(provider)
    return items


__all__ = [
    "Identity",
    "Provider",
    "SignInError",
    "TokenReply",
    "configured",
    "linkable",
    "providers",
]
