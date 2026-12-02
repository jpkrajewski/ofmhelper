# Copyright (C) 2026 jpkrajewski

import pytest
import requests
from pydantic import SecretStr

from ofmhelpers.config import settings
from ofmhelpers.integrations.senders.telegram import TelegramClient, TelegramError
from ofmhelpers.integrations.senders.telegram.constants import telegram_constants
from ofmhelpers.integrations.senders.telegram.fake import fake_telegram

_FAKE_CHAT = "4242"
_WRONG_TOKEN = "123456789:AAWrongTokenWrongTokenWrongTokenWro"


@pytest.fixture
def token(backend) -> SecretStr:
    if backend == "fake":
        return SecretStr(telegram_constants().fake_bot_credential)
    found = settings.telegram.bot_token
    if found is None:
        pytest.skip("no OFM_TELEGRAM_BOT_TOKEN in .env")
    return found


@pytest.fixture
def chat(backend) -> str:
    if backend == "fake":
        fake_telegram().wrote(int(_FAKE_CHAT))
        return _FAKE_CHAT
    chats = settings.telegram.chat_id_list()
    if not chats:
        pytest.skip("no OFM_TELEGRAM_CHAT_IDS in .env")
    return chats[0]


def test_the_token_names_its_bot(token):
    bot = TelegramClient(token.get_secret_value()).me()

    assert bot.is_bot
    assert bot.username


def test_a_wrong_token_is_refused_without_quoting_it(backend):
    with pytest.raises(TelegramError, match="getMe refused \\(401\\)") as raised:
        TelegramClient(_WRONG_TOKEN).me()

    assert _WRONG_TOKEN not in str(raised.value)


def test_a_dropped_connection_says_why_without_quoting_the_token(monkeypatch, caplog):
    client = TelegramClient(_WRONG_TOKEN)

    def handshake_reset(url, **_kwargs):
        msg = f"Max retries exceeded with url: {url} (SSLEOFError: EOF in violation)"
        raise requests.exceptions.SSLError(msg)

    monkeypatch.setattr(client._session, "post", handshake_reset)
    with caplog.at_level("WARNING"), pytest.raises(TelegramError) as raised:
        client.me()

    assert "Telegram getMe failed: Max retries exceeded" in str(raised.value)
    assert "SSLEOFError" in caplog.text
    assert _WRONG_TOKEN not in str(raised.value) + caplog.text


def test_a_message_reaches_a_chat(token, chat):
    sent = TelegramClient(token.get_secret_value()).send_message(
        chat,
        "Ascend: Telegram check",
    )

    assert str(sent.chat.id) == chat
    assert sent.text == "Ascend: Telegram check"


def test_the_chats_that_wrote_can_be_listed(token):
    assert isinstance(TelegramClient(token.get_secret_value()).chats(), list)
