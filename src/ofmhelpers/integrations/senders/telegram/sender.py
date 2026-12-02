# Copyright (C) 2026 jpkrajewski

import logging
from typing import override

from ofmhelpers.config import settings
from ofmhelpers.integrations.senders.base import Sender
from ofmhelpers.integrations.senders.telegram.client import (
    TelegramClient,
    telegram_client,
)
from ofmhelpers.integrations.senders.telegram.constants import telegram_constants
from ofmhelpers.integrations.senders.telegram.errors import (
    TelegramError,
    TelegramMovedError,
)
lazy from ofmhelpers.integrations.senders.schema import Event

logger = logging.getLogger(__name__)


def _units(text: str) -> int:
    return len(text.encode("utf-16-le")) // 2


def _cut(text: str, room: int) -> str:
    if _units(text) <= room:
        return text
    kept: list[str] = []
    used = 0
    for char in text:
        size = _units(char)
        if used + size > room - 1:
            break
        kept.append(char)
        used += size
    return "".join(kept) + telegram_constants().cut


def message_text(event: Event) -> str:
    url = event.url or ""
    link = url if url.startswith(("https://", "http://")) else ""
    if _units(link) > telegram_constants().max_text // 2:
        link = ""
    title = _cut(event.title, telegram_constants().max_text // 4)
    room = (
        telegram_constants().max_text
        - _units(title)
        - _units(link)
        - 2 * len(telegram_constants().gap)
    )
    body = _cut(event.text, room) if event.text and room > 1 else ""
    return telegram_constants().gap.join(part for part in (title, body, link) if part)


class TelegramSender(Sender):
    name = "telegram"

    @override
    def targets(self) -> list[str]:
        telegram = settings.telegram
        return telegram.chat_id_list() if telegram.bot_token is not None else []

    @override
    def pace_s(self, target: str) -> float:
        telegram = settings.telegram
        return telegram.group_pace_s if target.startswith("-") else telegram.chat_pace_s

    @override
    def send(self, target: str, event: Event) -> str:
        client = _client()
        text = message_text(event)
        try:
            sent = client.send_message(target, text)
        except TelegramMovedError as moved:
            logger.exception(
                "telegram: a group in OFM_TELEGRAM_CHAT_IDS became a supergroup:"
                " put %s there in its place",
                moved.chat_id,
            )
            sent = client.send_message(moved.chat_id, text)
        return f"{sent.chat.id}:{sent.message_id}"

    @override
    def delete(self, target: str, ref: str) -> None:
        chat_id, message_id = ref.rsplit(":", 1)
        _client().delete_message(chat_id, int(message_id))


def _client() -> TelegramClient:
    token = settings.telegram.bot_token
    if token is None:
        msg = "OFM_TELEGRAM_BOT_TOKEN is not set"
        raise TelegramError(msg, permanent=True)
    return telegram_client(token.get_secret_value())
