# Copyright (C) 2026 jpkrajewski

import logging
import os
from functools import lru_cache
from http import HTTPStatus

import requests
from pydantic import BaseModel, JsonValue, ValidationError

from ofmhelpers.config import settings
from ofmhelpers.integrations import outbound
from ofmhelpers.integrations.senders.telegram.errors import (
    TelegramError,
    TelegramMovedError,
)
from ofmhelpers.integrations.senders.telegram.models import (
    Bot,
    BotInProcess,
    Chat,
    DeleteMessage,
    GetMe,
    GetUpdates,
    Message,
    Reply,
    SendMessage,
    Update,
    UpdateId,
)

logger = logging.getLogger(__name__)


class TelegramClient:
    def __init__(self, token: str) -> None:
        self._token = token
        self._base = f"{settings.telegram.api_url.rstrip('/')}/bot{token}"
        self._session = outbound.mount(requests.Session())

    def me(self) -> Bot:
        return Bot.model_validate(self._call("getMe", GetMe()).result)

    def send_message(self, chat_id: str, text: str) -> Message:
        sent = self._call("sendMessage", SendMessage(chat_id=chat_id, text=text))
        return Message.model_validate(sent.result)

    def delete_message(self, chat_id: str, message_id: int) -> None:
        self._call(
            "deleteMessage",
            DeleteMessage(chat_id=chat_id, message_id=message_id),
        )

    def chats(self) -> list[Chat]:
        found: dict[int, Chat] = {}
        for raw in self._call("getUpdates", GetUpdates()).result:
            chat = Update.model_validate(raw).chat
            if chat is not None:
                found[chat.id] = chat
        return list(found.values())

    def updates(self, offset: int | None, wait_s: float) -> list[Update]:
        asked = GetUpdates(
            timeout=int(wait_s),
            allowed_updates=["message", "channel_post"],
            offset=offset,
        )
        found = self._call("getUpdates", asked, extra_wait_s=wait_s)
        return [read for raw in found.result if (read := _update(raw)) is not None]

    def _call(
        self,
        method: str,
        payload: BaseModel,
        extra_wait_s: float = 0,
    ) -> Reply:
        try:
            response = self._session.post(
                f"{self._base}/{method}",
                json=payload.model_dump(exclude_none=True),
                timeout=settings.telegram.timeout_s + extra_wait_s,
            )
        except requests.RequestException as exc:
            reason = str(exc).replace(self._token, "<token>")
            msg = f"Telegram {method} failed: {reason}"
            logger.warning("%s", msg)
            raise TelegramError(msg) from None
        try:
            reply = Reply.model_validate_json(response.content)
        except ValidationError:
            msg = f"Telegram {method} answered {response.status_code}, not JSON"
            raise TelegramError(msg) from None
        if not reply.ok:
            raise _refusal(method, reply)
        return reply


def _update(raw: JsonValue) -> Update | None:
    try:
        return Update.model_validate(raw)
    except ValidationError:  # silent: the error quotes someone's words
        return _skipped(raw)


def _skipped(raw: JsonValue) -> Update | None:
    try:
        update_id = UpdateId.model_validate(raw).update_id
    except ValidationError:  # silent: not even an update id to skip by
        return None
    logger.warning("telegram update %s unreadable, skipped", update_id)
    return Update(update_id=update_id)


def _refusal(method: str, reply: Reply) -> TelegramError:
    msg = f"Telegram {method} refused ({reply.error_code}): {reply.description}"
    params = reply.parameters
    if params is not None and params.migrate_to_chat_id is not None:
        return TelegramMovedError(msg, str(params.migrate_to_chat_id))
    if params is not None and params.retry_after is not None:
        return TelegramError(msg, retry_after=params.retry_after)
    code = reply.error_code or 0
    permanent = HTTPStatus.BAD_REQUEST <= code < HTTPStatus.INTERNAL_SERVER_ERROR
    return TelegramError(
        msg,
        permanent=permanent and code != HTTPStatus.TOO_MANY_REQUESTS,
    )


def telegram_client(token: str) -> TelegramClient:
    return _client(BotInProcess(token=token, pid=os.getpid()))


@lru_cache(maxsize=4)
def _client(bot: BotInProcess) -> TelegramClient:
    return TelegramClient(bot.token)


@lru_cache(maxsize=2)
def bot_name(token: str) -> str:
    return telegram_client(token).me().username
