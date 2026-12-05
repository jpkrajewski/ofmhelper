# Copyright (C) 2026 jpkrajewski

from pydantic import BaseModel, ConfigDict

from ofmhelpers.db.self_links import store as self_links
from ofmhelpers.db.short_links import store
from ofmhelpers.db.users import store as users
from ofmhelpers.integrations.short_links.providers import (
    get_link_provider,
    link_providers,
)
from ofmhelpers.integrations.short_links.providers.base import local_key_for
lazy from ofmhelpers.db.short_links.models import ProviderState
lazy from ofmhelpers.integrations.short_links.providers import LinkProvider


class KeyedProvider(BaseModel):
    model_config = ConfigDict(frozen=True)

    user_id: int
    provider: str


def api_key(user_id: int, provider: str) -> str | None:
    local = local_key_for(get_link_provider(provider), user_id)
    if local is not None:
        return local
    saved = users.api_keys(user_id).get(provider)
    if saved:
        return saved
    user = users.get_user(user_id)
    if user is not None and user.is_password_account and user.active:
        return get_link_provider(provider).default_key()
    return None


def client(user_id: int, provider: str) -> LinkProvider | None:
    key = api_key(user_id, provider)
    return get_link_provider(provider)(key) if key else None


def keyed_providers(user_id: int) -> list[str]:
    keys: list[str] = []
    for key in link_providers():
        if api_key(user_id, key):
            keys.append(key)
    return keys


def keyed() -> list[KeyedProvider]:
    keyed_providers_2: list[KeyedProvider] = []
    for user in users.list_users():
        if user.active:
            for provider in keyed_providers(user.id):
                keyed_providers_2.append(
                    KeyedProvider(user_id=user.id, provider=provider),
                )
    return keyed_providers_2


def provider_states(user_id: int) -> list[ProviderState]:
    return store.provider_states(
        user_id,
        keyed_providers(user_id),
        self_links.active_hosts(user_id),
    )
