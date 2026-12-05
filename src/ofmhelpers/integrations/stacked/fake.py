# Copyright (C) 2026 jpkrajewski

import json
import threading
from datetime import datetime
from enum import StrEnum
from functools import lru_cache
from http import HTTPStatus
from typing import Any, override
from urllib.parse import parse_qsl, unquote, urlsplit
lazy from collections.abc import Mapping

from pydantic import BaseModel, ConfigDict, Field
lazy import requests

from ofmhelpers.integrations.outbound import FakeHandler, FakeReply, FakeRoute
from ofmhelpers.integrations.stacked.constants import stacked_constants

CREATOR = "user_fake_creator"
CREATOR_KEY = "stk_live_fake_creator"
AGENCY_KEY = "stk_live_fake_agency"


class FakeCreator(BaseModel):
    user_id: str = Field(serialization_alias="userId")
    username: str
    access_types: list[str] = Field(serialization_alias="accessTypes")


class AccessType(StrEnum):
    OWNER = "owner"
    AGENCY = "agency"


class AccountType(StrEnum):
    CREATOR = "creator"
    AGENCY = "agency"


def _creator(user_id: str, access: AccessType) -> FakeCreator:
    return FakeCreator(
        user_id=user_id,
        username=user_id.removeprefix("user_"),
        access_types=[access],
    )


class FakeMessage(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    message_id: int = Field(serialization_alias="messageId")
    user_id: str = Field(serialization_alias="userId")
    created_at: int = Field(serialization_alias="createdAt")
    type: str
    custom_type: str = Field(serialization_alias="customType")
    text: str


class FakeStacked:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []
        self.chats: dict[str, list[dict[str, Any]]] = {}
        self.webhooks: dict[str, list[dict[str, Any]]] = {}
        self.fail_next: list[FakeReply] = []
        self.sales: dict[str, list[tuple[float, int]]] = {}
        self.subscribers: dict[str, list[tuple[float, int]]] = {}
        self._messages: dict[str, list[dict[str, Any]]] = {}
        self._last_id = 1000
        self._lock = threading.Lock()

    def add_chat(self, creator: str, fan: str, channel_url: str) -> None:
        members = []
        for user_id in (creator, fan):
            members.append(
                {
                    "userId": user_id,
                    "nickname": user_id,
                    "isOnline": False,
                    "lastSeenAt": 0,
                    "isBlockedByCreator": False,
                    "isBlockingCreator": False,
                },
            )
        self.chats.setdefault(creator, []).append(
            {
                "channelUrl": channel_url,
                "name": f"{creator} & {fan}",
                "customType": "DIRECT",
                "createdAt": stacked_constants().start_ms // 1000,
                "memberUserIds": [creator, fan],
                "members": members,
                "messageCount": 0,
                "unreadMessageCount": 0,
            },
        )
        self._messages[channel_url] = []

    def add_message(
        self,
        channel_url: str,
        user_id: str,
        text: str,
        at_ms: int | None = None,
    ) -> FakeMessage:
        self._last_id += 1
        made = FakeMessage(
            message_id=self._last_id,
            user_id=user_id,
            created_at=at_ms or stacked_constants().start_ms + self._last_id,
            type="MESG" if user_id else "ADMM",
            custom_type="" if user_id else "SENDBIRD:AUTO_EVENT_MESSAGE",
            text=text,
        )
        message = made.model_dump(by_alias=True)
        self._messages[channel_url].insert(0, message)
        chat = next(
            c
            for chats in self.chats.values()
            for c in chats
            if c["channelUrl"] == channel_url
        )
        chat["messageCount"] += 1
        chat["lastMessage"] = dict(message)
        return made

    def add_reaction(
        self,
        channel_url: str,
        message_id: int,
        user_id: str,
        at_ms: int,
    ) -> None:
        message = next(
            m for m in self._messages[channel_url] if m["messageId"] == message_id
        )
        message.setdefault("reactions", []).append(
            {"key": "fire", "userIds": [user_id], "updatedAt": at_ms},
        )

    def sold(self, creator: str, gross_cents: int, at: float) -> None:
        self.sales.setdefault(creator, []).append((at, gross_cents))

    def subscribed(self, creator: str, at: float) -> None:
        self.subscribers.setdefault(creator, []).append((at, 1))

    def handle(self, request: requests.PreparedRequest) -> FakeReply:
        url = urlsplit(request.url or "")
        with self._lock:
            self.calls.append((request.method or "", url.path))
            failure = self.fail_next.pop(0) if self.fail_next else None
        if failure is not None:
            return failure
        token = str(request.headers.get("Authorization") or "").removeprefix("Bearer ")
        reachable = _REACHABLE.get(token)
        if reachable is None:
            return _error(HTTPStatus.UNAUTHORIZED, "invalid API key")
        query = dict(parse_qsl(url.query))
        parts = url.path.removeprefix(stacked_constants().prefix).split("/")
        if parts in (["me"], ["creators"]):
            return self._account(parts, token, reachable)
        return self._for_creator(request, parts, query, reachable)

    def _account(self, parts: list[str], token: str, reachable: list[str]) -> FakeReply:
        if parts == ["me"]:
            return FakeReply.json_body(_me(token).model_dump())
        access = AccessType.OWNER if token == CREATOR_KEY else AccessType.AGENCY
        model_dump_results = []
        for reachable_item in reachable:
            model_dump_results.append(
                _creator(reachable_item, access).model_dump(by_alias=True),
            )
        return FakeReply.json_body({"creators": model_dump_results})

    def _for_creator(
        self,
        request: requests.PreparedRequest,
        parts: list[str],
        query: Mapping[str, str],
        reachable: list[str],
    ) -> FakeReply:
        creator = query.get("creatorUserId")
        if not creator:
            return _error(
                HTTPStatus.BAD_REQUEST,
                "creatorUserId is required "
                "(query param or X-Stacked-Creator-User-Id header)",
            )
        if creator not in reachable:
            return _error(
                HTTPStatus.FORBIDDEN,
                "api key does not have access to this creator",
            )
        if parts == ["chats"]:
            return self._chats(creator, query)
        if parts == ["earnings"]:
            return self._earnings(creator, query)
        if parts == ["subscribers", "summary"]:
            return self._subscribers(creator, query)
        if parts[0] == "webhooks":
            return self._webhooks(request, creator, parts)
        match parts:
            case ["chats", channel, "messages"]:
                return self._chat_messages(creator, unquote(channel), query)
            case _:
                pass
        return _error(HTTPStatus.NOT_FOUND, "not found")

    def _in_window(
        self,
        items: list[tuple[float, int]],
        query: Mapping[str, str],
    ) -> list[int]:
        start = _seconds(query["startTime"])
        end = _seconds(query["endTime"])
        values: list[int] = []
        for at, value in items:
            if start <= at < end:
                values.append(value)
        return values

    def _earnings(self, creator: str, query: Mapping[str, str]) -> FakeReply:
        gross = sum(self._in_window(self.sales.get(creator, []), query))
        summary = {
            "creatorUserId": creator,
            "currency": "usd",
            "grossUnitAmount": gross,
            "netUnitAmount": gross * 9 // 10,
            "windowStart": query["startTime"],
            "windowEnd": query["endTime"],
            "series": [],
        }
        return FakeReply.json_body({"earnings": [summary]})

    def _subscribers(self, creator: str, query: Mapping[str, str]) -> FakeReply:
        new = len(self._in_window(self.subscribers.get(creator, []), query))
        summary = {
            "creatorUserId": creator,
            "activeSubscribers": new,
            "newSubscribers": new,
            "canceledSubscribers": 0,
            "resubscribers": 0,
            "windowStart": query["startTime"],
            "windowEnd": query["endTime"],
            "series": [],
        }
        return FakeReply.json_body({"summaries": [summary]})

    def _webhooks(
        self,
        request: requests.PreparedRequest,
        creator: str,
        parts: list[str],
    ) -> FakeReply:
        token = str(request.headers.get("Authorization") or "").removeprefix("Bearer ")
        held = creator if token == CREATOR_KEY else f"{token}:{creator}"
        mine = self.webhooks.setdefault(held, [])
        if request.method == "GET":
            return FakeReply.json_body({"webhooks": mine})
        if request.method == "DELETE":
            items_2 = []
            for mine_item in mine:
                if mine_item["id"] != parts[1]:
                    items_2.append(mine_item)
            mine[:] = items_2
            return FakeReply.json_body({})
        body = request.body if isinstance(request.body, bytes | str) else "{}"
        sent = json.loads(body or "{}")
        self._last_id += 1
        made = {
            "id": f"wh_{self._last_id}",
            "url": sent["url"],
            "events": sent["events"],
        }
        mine.append(made)
        return FakeReply.json_body({**made, "secret": f"whsec_{self._last_id}"})

    def _chats(self, creator: str, query: Mapping[str, str]) -> FakeReply:
        stored = self.chats.get(creator, [])
        ranked = []
        for index, chat in enumerate(stored):
            ranked.append((ChatActivity.model_validate(chat).created(), -index))
        ranked.sort(reverse=True)
        chats = []
        for _created, negative_index in ranked:
            chats.append(stored[-negative_index])
        start = int(query.get("cursor", 0))
        end = start + min(
            int(query.get("limit", stacked_constants().default_page)),
            stacked_constants().max_page,
        )
        body: dict[str, Any] = {"chats": chats[start:end]}
        if end < len(chats):
            body["nextCursor"] = str(end)
        return FakeReply.json_body(body)

    def _chat_messages(
        self,
        creator: str,
        channel_url: str,
        query: Mapping[str, str],
    ) -> FakeReply:
        if not any(c["channelUrl"] == channel_url for c in self.chats.get(creator, [])):
            return _error(HTTPStatus.NOT_FOUND, "failed to fetch chat")
        messages = self._messages[channel_url]
        before = query.get("beforeMessageId")
        if before:
            items_2 = []
            for message_item in messages:
                if message_item["messageId"] < int(before):
                    items_2.append(message_item)
            messages = items_2
        limit = min(
            int(query.get("limit", stacked_constants().default_page)),
            stacked_constants().max_page,
        )
        return FakeReply.json_body({"messages": messages[:limit]})


_REACHABLE = {
    CREATOR_KEY: [CREATOR],
    AGENCY_KEY: [CREATOR, stacked_constants().other_creator],
}


class LastMessage(BaseModel):
    created_at: float = Field(default=0, alias="createdAt")


class ChatActivity(BaseModel):
    last_message: LastMessage | None = Field(default=None, alias="lastMessage")

    def created(self) -> float:
        return self.last_message.created_at if self.last_message else 0


def _seconds(rfc3339: str) -> float:
    return datetime.fromisoformat(rfc3339).timestamp()


class FakeAccount(BaseModel):
    type: AccountType
    id: str


class FakeMe(BaseModel):
    account: FakeAccount
    name: str = "Fake key"
    scopes: list[str] = ["chat:read"]


def _me(token: str) -> FakeMe:
    account = (
        FakeAccount(type=AccountType.CREATOR, id=CREATOR)
        if token == CREATOR_KEY
        else FakeAccount(type=AccountType.AGENCY, id=stacked_constants().agency)
    )
    return FakeMe(account=account)


def _error(status: HTTPStatus, message: str) -> FakeReply:
    return FakeReply.json_body({"error": message}, status)


@lru_cache(maxsize=1)
def fake_stacked() -> FakeStacked:
    return FakeStacked()


class StackedHandler(FakeHandler):
    @override
    def __call__(
        self,
        request: requests.PreparedRequest,
        _proxies: Mapping[str, str],
    ) -> FakeReply:
        return fake_stacked().handle(request)


def routes() -> list[FakeRoute]:
    return [FakeRoute(host=stacked_constants().host, handler=StackedHandler())]
