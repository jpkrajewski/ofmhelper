# Copyright (C) 2026 jpkrajewski

import logging
from functools import lru_cache
lazy from collections.abc import Callable

from redis.exceptions import RedisError

from ofmhelpers.cache import enqueue
from ofmhelpers.config import settings
from ofmhelpers.db.jobs.store import create_job
from ofmhelpers.features.account import telegram as telegram_link
from ofmhelpers.features.events.dispatch import deliver_to
from ofmhelpers.features.jobs.runner import run_job
from ofmhelpers.features.reports import daily
from ofmhelpers.features.reports.constants import reports_constants
from ofmhelpers.integrations.senders.telegram import inbox
from ofmhelpers.integrations.senders.telegram.client import bot_name, telegram_client
from ofmhelpers.integrations.senders.telegram.errors import TelegramError
lazy from ofmhelpers.integrations.senders.schema import Event

logger = logging.getLogger(__name__)

ASKS: dict[str, Callable[[], list[Event]]] = {
    "money": daily.money_now,
}
TASK = "report_ask"


class _Reading:
    def __init__(self) -> None:
        self.failed = False


@lru_cache(maxsize=1)
def _reading() -> _Reading:
    return _Reading()


def pause_s() -> float:
    return (
        reports_constants().after_failure_s
        if _reading().failed
        else reports_constants().next_read_s
    )


def answer_asks() -> None:
    token = settings.telegram.bot_token
    if token is None:
        return
    state = _reading()
    try:
        secret = token.get_secret_value()
        found = inbox.read(telegram_client(secret), set(ASKS), bot_name(secret))
        for ask in found.asks:
            _start(ask.chat_id, ask.word)
            logger.info("telegram: %r asked", ask.word)
        for start in found.starts:
            telegram_link.link(start)
        inbox.confirm(found)
    except TelegramError, RedisError:
        state.failed = True
        logger.warning("telegram asks not read", exc_info=True)
        return
    except Exception:
        state.failed = True
        raise
    state.failed = False


def _start(chat_id: str, word: str) -> None:
    job_id = create_job(TASK, {"word": word})
    enqueue(run_job, (job_id, answer, {"chat_id": chat_id, "word": word}))


def answer(chat_id: str, word: str) -> None:
    for event in ASKS[word]():
        deliver_to(reports_constants().sender, chat_id, event)
