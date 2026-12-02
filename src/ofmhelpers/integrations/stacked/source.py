# Copyright (C) 2026 jpkrajewski

import logging
from abc import ABC, abstractmethod
from typing import override
lazy from collections.abc import Iterator, Mapping

from ofmhelpers.db.chats.schema import (
    ChatDelivery,
    ChatModel,
    ChatModels,
    ChatPlatform,
    ChatRead,
    CreatedSubscription,
    ReadScope,
    Subscription,
)
from ofmhelpers.integrations.chat_source import ChatSource
from ofmhelpers.integrations.stacked import history, webhooks
from ofmhelpers.integrations.stacked.client import StackedClient, reach
from ofmhelpers.integrations.stacked.constants import stacked_constants
from ofmhelpers.integrations.stacked.errors import (
    StackedAuthError,
    StackedForbiddenError,
)

logger = logging.getLogger(__name__)


class KeyRing(ABC):
    @abstractmethod
    def keys(self) -> list[str]: ...


class StackedSource(ChatSource):
    platform = ChatPlatform.STACKED
    mass_reaches_chats = True
    bulk_sends_unflagged = True
    events = stacked_constants().events

    def __init__(self, keys: KeyRing) -> None:
        self._keys = keys

    @override
    def configured(self) -> bool:
        return bool(self._keys.keys())

    @override
    def models(self) -> ChatModels:
        reached = reach(self._keys.keys())
        found = []
        for found_item in reached.found:
            found.append(
                ChatModel(
                    model_id=found_item.creator.user_id,
                    username=found_item.creator.username,
                    client=found_item.client,
                    owner=found_item.creator.user_id,
                ),
            )
        return ChatModels(
            found=found,
            failed=reached.failed,
            unread=reached.refused,
        )

    @override
    def new_reads(self, model: ChatModel, scope: ReadScope) -> Iterator[ChatRead]:
        return history.new_reads(
            model.client,
            model.model_id,
            model.username,
            scope.seen,
            scope.oldest,
            scope.open_channels,
        )

    @override
    def shared_secret(self) -> str:
        return ""

    @override
    def subscriptions(self, model: ChatModel) -> list[Subscription]:
        subscriptions_2: list[Subscription] = []
        for webhook in model.client.webhooks(model.model_id):
            subscriptions_2.append(
                Subscription(id=webhook.id, url=webhook.url, events=webhook.events),
            )
        return subscriptions_2

    @override
    def subscribe(self, model: ChatModel, url: str) -> CreatedSubscription:
        self._retire_elsewhere(model, url)
        made = model.client.create_webhook(model.model_id, url, self.events)
        return CreatedSubscription(id=made.id, url=made.url, secret=made.secret)

    def _retire_elsewhere(self, model: ChatModel, url: str) -> None:
        every_key = self._keys.keys()
        for api_key in every_key:
            other = StackedClient(api_key)
            if other.same_key(model.client):
                continue
            try:
                unique_user_ids = set()
                for creator in other.info().creators:
                    unique_user_ids.add(creator.user_id)
                if model.model_id not in unique_user_ids:
                    continue
                for hook in other.webhooks(model.model_id):
                    if hook.url == url:
                        other.delete_webhook(model.model_id, hook.id)
                        logger.info(
                            "stacked %s: destination of key %s retired",
                            model.username,
                            other.key_hint,
                        )
            except StackedAuthError, StackedForbiddenError:
                logger.warning(
                    "stacked %s: key %s refused, its destination left",
                    model.username,
                    other.key_hint,
                    exc_info=True,
                )

    @override
    def unsubscribe(self, model: ChatModel, subscription_id: str) -> None:
        model.client.delete_webhook(model.model_id, subscription_id)

    @override
    def answers_unsigned(self, raw: bytes, headers: Mapping[str, str]) -> bool:
        return False

    @override
    def verified(self, secret: str, raw: bytes, headers: Mapping[str, str]) -> bool:
        return webhooks.verified(secret, raw, headers)

    @override
    def deliveries(self, raw: bytes) -> list[ChatDelivery]:
        return webhooks.deliveries(raw)
