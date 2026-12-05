# Copyright (C) 2026 jpkrajewski

from ofmhelpers.integrations.senders.errors import SendError


class TelegramError(SendError): ...


class TelegramMovedError(TelegramError):
    def __init__(self, message: str, chat_id: str) -> None:
        super().__init__(message, permanent=True)
        self.chat_id = chat_id
