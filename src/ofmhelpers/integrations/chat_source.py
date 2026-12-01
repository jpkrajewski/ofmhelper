# Copyright (C) 2026 jpkrajewski

from abc import ABC, abstractmethod
lazy from collections.abc import Iterator, Mapping

lazy from ofmhelpers.db.chats.schema import (
    ChatDelivery,
    ChatModel,
    ChatModels,
    ChatPlatform,
    ChatRead,
    CreatedSubscription,
    ReadScope,
    Subscription,
)


class ChatSourceError(Exception): ...


class ChatSource(ABC):
    platform: ChatPlatform
    mass_reaches_chats: bool
    bulk_sends_unflagged: bool
    events: list[str]

    @abstractmethod
    def configured(self) -> bool: ...

    @abstractmethod
    def models(self) -> ChatModels: ...

    @abstractmethod
    def new_reads(self, model: ChatModel, scope: ReadScope) -> Iterator[ChatRead]: ...

    @abstractmethod
    def shared_secret(self) -> str: ...

    @abstractmethod
    def subscriptions(self, model: ChatModel) -> list[Subscription]: ...

    @abstractmethod
    def subscribe(self, model: ChatModel, url: str) -> CreatedSubscription: ...

    @abstractmethod
    def unsubscribe(self, model: ChatModel, subscription_id: str) -> None: ...

    @abstractmethod
    def answers_unsigned(self, raw: bytes, headers: Mapping[str, str]) -> bool: ...

    @abstractmethod
    def verified(self, secret: str, raw: bytes, headers: Mapping[str, str]) -> bool: ...

    @abstractmethod
    def deliveries(self, raw: bytes) -> list[ChatDelivery]: ...
