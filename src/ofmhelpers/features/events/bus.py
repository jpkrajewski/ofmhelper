# Copyright (C) 2026 jpkrajewski

import logging

from ofmhelpers.cache import JobQueue, QueueName
from ofmhelpers.config import settings
from ofmhelpers.features.events.dispatch import dispatch
from ofmhelpers.integrations.senders.schema import Event

logger = logging.getLogger(__name__)


def _absolute(event: Event) -> Event:
    base = settings.web.base_url.rstrip("/")
    if event.url and event.url.startswith("/") and base:
        return Event(
            name=event.name,
            title=event.title,
            text=event.text,
            url=f"{base}{event.url}",
            key=event.key,
            replaces=event.replaces,
            at=event.at,
            owner_id=event.owner_id,
        )
    return event


def emit(event: Event) -> None:
    if not isinstance(event, Event):
        logger.warning("emit takes an Event, not %r", event)
        return
    try:
        JobQueue(name=QueueName.EVENTS).put(
            dispatch,
            (_absolute(event).model_dump(mode="json"),),
        )
    except Exception:
        logger.warning("event %s not queued", event.name, exc_info=True)
