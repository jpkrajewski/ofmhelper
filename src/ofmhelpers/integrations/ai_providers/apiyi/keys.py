# Copyright (C) 2026 jpkrajewski

from types import MappingProxyType

from ofmhelpers.config import settings
from ofmhelpers.integrations.ai_providers.apiyi.constants import apiyi_constants
from ofmhelpers.integrations.ai_providers.schema import KeySlot


def group_of(model_id: str) -> str:
    name = model_id.lower()
    return next(
        (
            g
            for prefix, g in apiyi_constants().group_of_prefix
            if name.startswith(prefix)
        ),
        apiyi_constants().default,
    )


def _slot(group: str) -> str:
    return "apiyi" if group == apiyi_constants().default else f"apiyi-{group}"


def slot_of(model_id: str) -> str:
    return _slot(group_of(model_id))


def slot_listing(model_ids: list[str]) -> str | None:
    groups = set()
    for model_id in model_ids:
        groups.add(group_of(model_id))
    found = next(
        (
            g
            for g in (
                apiyi_constants().default,
                apiyi_constants().wan,
                apiyi_constants().seedance,
            )
            if g in groups
        ),
        None,
    )
    return None if found is None else _slot(found)


SLOTS = (
    KeySlot(id="apiyi", label="APIYI"),
    KeySlot(id=f"apiyi-{apiyi_constants().wan}", label="APIYI Wan & HappyHorse"),
    KeySlot(id=f"apiyi-{apiyi_constants().seedance}", label="APIYI Seedance"),
)


def admin_keys() -> MappingProxyType[str, str]:
    apiyi = settings.apiyi
    keys = {
        apiyi_constants().wan: apiyi.api_key_admin,
        apiyi_constants().seedance: apiyi.api_key_seedance,
        apiyi_constants().default: apiyi.api_key_default,
    }
    mapping = {}
    for group, key in keys.items():
        if key:
            mapping[group] = key
    return MappingProxyType(mapping)


def key_for(model_id: str, given: str) -> str:
    keys = admin_keys()
    if given not in keys.values():
        return given
    return keys.get(group_of(model_id)) or given
