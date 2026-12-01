# Copyright (C) 2026 jpkrajewski

from abc import ABC, abstractmethod

lazy from ofmhelpers.integrations.senders.schema import Event


class SendError(Exception):
    def __init__(
        self,
        message: str,
        *,
        retry_after: float | None = None,
        permanent: bool = False,
    ) -> None:
        super().__init__(message)
        self.retry_after = retry_after
        self.permanent = permanent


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
