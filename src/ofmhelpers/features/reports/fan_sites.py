# Copyright (C) 2026 jpkrajewski

import logging
from abc import ABC, abstractmethod
from datetime import UTC, datetime
from typing import override

from pydantic import BaseModel

from ofmhelpers.config import settings
from ofmhelpers.db.chats import store as chats
from ofmhelpers.db.chats.schema import ChatPlatform, DeliveryKind
from ofmhelpers.features.account.stacked_keys import StackedKeys
from ofmhelpers.integrations.stacked import StackedClient, StackedError, reachable

logger = logging.getLogger(__name__)


class FanStats(BaseModel):
    subs: int
    cents: int


class FanSite(ABC):
    platform: ChatPlatform

    @abstractmethod
    def models(self) -> list[str]:
        raise NotImplementedError

    @abstractmethod
    def stats(self, username: str) -> FanStats | None:
        raise NotImplementedError


class StackedSite(FanSite):
    platform = ChatPlatform.STACKED

    def __init__(self, since: float, until: float) -> None:
        self._start = datetime.fromtimestamp(since, UTC)
        self._end = datetime.fromtimestamp(until, UTC)
        mapping = {}
        for reach in reachable(StackedKeys().keys()):
            mapping[reach.creator.username] = (reach.client, reach.creator.user_id)
        self._reach: dict[str, tuple[StackedClient, str]] = mapping

    @override
    def models(self) -> list[str]:
        return sorted(self._reach)

    @override
    def stats(self, username: str) -> FanStats | None:
        found = self._reach.get(username)
        if found is None:
            return None
        client, user_id = found
        try:
            subs = client.subscriber_summary(user_id, self._start, self._end)
            sold = client.earnings(user_id, self._start, self._end)
        except StackedError:
            logger.warning("stacked numbers of %s unavailable", username, exc_info=True)
            return None
        return FanStats(
            subs=(subs.new + subs.returning) if subs else 0,
            cents=sold.gross_cents if sold else 0,
        )


class FanvueSite(FanSite):
    platform = ChatPlatform.FANVUE

    def __init__(self, since: float, until: float) -> None:
        _subs = {}
        for each_t in chats.counts_between(DeliveryKind.SUBSCRIBED, since, until):
            if each_t.platform == self.platform:
                _subs[each_t.model_username] = each_t.count
        self._subs = _subs
        _cents = {}
        for each_t_2 in chats.sales_between(since, until):
            if each_t_2.platform == self.platform:
                _cents[each_t_2.model_username] = each_t_2.cents
        self._cents = _cents

    @override
    def models(self) -> list[str]:
        return chats.models(self.platform)

    @override
    def stats(self, username: str) -> FanStats | None:
        if not settings.fanvue.event_secret:
            return None
        return FanStats(
            subs=self._subs.get(username, 0),
            cents=self._cents.get(username, 0),
        )


def fan_sites(since: float, until: float) -> list[FanSite]:
    return [StackedSite(since, until), FanvueSite(since, until)]
