# Copyright (C) 2026 jpkrajewski

from abc import ABC, abstractmethod

lazy from ofmhelpers.integrations.senders.schema import Event


class Sender(ABC):
    name: str

    @abstractmethod
    def targets(self) -> list[str]: ...

    @abstractmethod
    def pace_s(self, target: str) -> float: ...

    @abstractmethod
    def send(self, target: str, event: Event) -> str | None: ...

    @abstractmethod
    def delete(self, target: str, ref: str) -> None: ...
