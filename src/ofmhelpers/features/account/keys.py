# Copyright (C) 2026 jpkrajewski

import logging
from types import MappingProxyType
from typing import Self

from pydantic import BaseModel, ConfigDict

from ofmhelpers.db.users import store as users
from ofmhelpers.db.users.schema import Role, SavedKeys
from ofmhelpers.features.account.constants import account_constants
from ofmhelpers.integrations.ai_providers.base import key_slot_for, slot_of_key_for
from ofmhelpers.integrations.ai_providers.registry import ProviderFactory
lazy from ofmhelpers.integrations.ai_providers.base import Provider
lazy from ofmhelpers.integrations.ai_providers.tasks import ProviderTask

logger = logging.getLogger(__name__)


def key_tail(api_key: str) -> str | None:
    return (
        api_key[-account_constants().key_tail :]
        if len(api_key) >= 2 * account_constants().key_tail
        else None
    )


def _model_id(model: str) -> str:
    return model.partition(":")[2] or model


class Keys(BaseModel):
    model_config = ConfigDict(frozen=True)

    user_id: int
    admin: bool
    saved: SavedKeys

    @classmethod
    def of(cls, user_id: int) -> Self:
        user = users.get_user(user_id)
        if user is not None and user.role == Role.VA:
            owner = user.owner_id
            saved = users.api_keys(owner) if owner is not None else SavedKeys()
            return cls(user_id=user_id, admin=False, saved=saved)
        return cls(
            user_id=user_id,
            admin=user is not None and user.is_admin,
            saved=users.api_keys(user_id),
        )

    def _own(self, provider: type[Provider]) -> list[str]:
        found = []
        for slot in provider.key_slots():
            found.append(self.saved.get(slot.id))
        keys_2: list[str] = []
        for key in found:
            if key:
                keys_2.append(key)
        return keys_2

    def _env(self, provider: type[Provider]) -> list[str]:
        if not self.admin:
            return []
        default = provider.default_key()
        return [*([default] if default else []), *provider.env_keys()]

    def prefill(self, provider: str) -> str:
        cls = ProviderFactory().provider_class(provider)
        return next(iter([*self._own(cls), *self._env(cls)]), "")

    def for_run(self, provider: str, model: str, typed: str) -> str:
        cls = ProviderFactory().provider_class(provider)
        typed = "" if typed.strip() == account_constants().saved_key else typed.strip()
        known = [*self._own(cls), *self._env(cls)]
        if typed and typed not in known:
            return typed
        wanted = key_slot_for(cls, _model_id(model))
        first = [self.saved.get(wanted), self.saved.get(cls.key_slots()[0].id)]
        ordered = list(dict.fromkeys(key for key in [*first, *known] if key))
        fitting = (key for key in ordered if slot_of_key_for(cls, key) == wanted)
        return next(fitting, next(iter(ordered), ""))


def keep_used(user_id: int, made: list[ProviderTask]) -> None:
    user = users.get_user(user_id)
    if user is None or user.role == Role.VA:
        return
    saved = users.api_keys(user_id)
    for task in made:
        cls = ProviderFactory().provider_class(task.provider)
        slot = key_slot_for(cls, _model_id(task.model))
        if not cls.needs_key or not task.api_key or task.api_key in cls.env_keys():
            continue
        if saved.get(slot):
            continue
        users.set_api_key(user_id, slot, task.api_key)
        saved = users.api_keys(user_id)
        logger.info("user %s: %s key kept from a run", user_id, slot)


def prefilled(user_id: int | None) -> MappingProxyType[str, str]:
    names = ProviderFactory().names()
    if user_id is None:
        return MappingProxyType(dict.fromkeys(names, ""))
    keys = Keys.of(user_id)
    mapping = {}
    for name in names:
        mapping[name] = account_constants().saved_key if keys.prefill(name) else ""
    return MappingProxyType(
        mapping,
    )


def known_provider(provider: str) -> None:
    ProviderFactory().provider_class(provider)
