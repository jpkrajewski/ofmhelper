# Copyright (C) 2026 jpkrajewski

import logging
import time
from abc import ABC, abstractmethod
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from typing import override

import httpx
from pydantic import ValidationError

from ofmhelpers.config import settings
from ofmhelpers.db.documents.farm_macs import MacHealth
from ofmhelpers.features.farm.constants import farm_constants
from ofmhelpers.features.farm.errors import MacUnreachableError, ReplyTooLargeError
from ofmhelpers.features.farm.schema import HealthAnswer, HttpReply
from ofmhelpers.features.farm.ticket import TicketRequest, Tickets
lazy from ofmhelpers.db.farm_macs.repository import FarmMacRepository
lazy from ofmhelpers.db.farm_macs.schema import Mac, PollTarget
lazy from ofmhelpers.features.farm.transports import Transport

logger = logging.getLogger(__name__)


class MacHttp(ABC):
    @abstractmethod
    def get(self, url: str, ticket: str, timeout_s: float) -> HttpReply: ...


class HttpxMacHttp(MacHttp):
    def __init__(self, client: httpx.Client | None = None) -> None:
        self._client = client or httpx.Client(follow_redirects=False)

    @override
    def get(self, url: str, ticket: str, timeout_s: float) -> HttpReply:
        limit = farm_constants().health_body_max
        body = bytearray()
        deadline = time.monotonic() + timeout_s
        try:
            with self._client.stream(
                "GET",
                url,
                headers={"X-Farm-Ticket": ticket},
                timeout=timeout_s,
            ) as reply:
                for chunk in reply.iter_bytes():
                    body.extend(chunk)
                    if time.monotonic() > deadline:
                        msg = f"health answer took longer than {timeout_s} s"
                        raise MacUnreachableError(msg)
                    if len(body) > limit:
                        msg = f"health answer is larger than {limit} bytes"
                        raise ReplyTooLargeError(msg)
                status = reply.status_code
        except httpx.HTTPError as exc:
            raise MacUnreachableError(str(exc)) from exc
        return HttpReply(status=status, body=bytes(body))


class HealthPoller:
    def __init__(
        self,
        macs: FarmMacRepository,
        transport: Transport,
        tickets: Tickets,
        http: MacHttp,
    ) -> None:
        self._macs = macs
        self._transport = transport
        self._tickets = tickets
        self._http = http

    def poll_all(self) -> int:
        targets = self._macs.pollable()
        if not targets:
            return 0
        with ThreadPoolExecutor(max_workers=farm_constants().poll_workers) as pool:
            done = list(pool.map(self.poll, targets))
        return len(done)

    def poll(self, target: PollTarget) -> MacHealth:
        mac = target.mac
        ticket = self._tickets.monitor(
            TicketRequest(
                mac_id=mac.id,
                key=target.ticket_key,
                method="GET",
                path=farm_constants().health_path,
                now=datetime.now(UTC),
            ),
        )
        url = f"http://{self._transport.upstream(mac)}{farm_constants().health_path}"
        started = time.perf_counter()
        health = self._ask(mac, url, ticket, started)
        seen = datetime.now(UTC) if health.ok else None
        self._macs.record_health(mac.id, health, seen)
        return health

    def _ask(self, mac: Mac, url: str, ticket: str, started: float) -> MacHealth:
        try:
            reply = self._http.get(url, ticket, settings.farm.health_timeout_s)
        except (MacUnreachableError, ReplyTooLargeError) as exc:
            logger.warning("farm: %s is not answering", mac.id, exc_info=True)
            return MacHealth(
                ok=False,
                error=str(exc)[: farm_constants().health_error_max],
            )
        if reply.status != httpx.codes.OK:
            logger.warning("farm: %s health answered %s", mac.id, reply.status)
            return MacHealth(ok=False, error=f"health answered {reply.status}")
        try:
            answer = HealthAnswer.model_validate_json(reply.body)
        except ValidationError:
            logger.warning(
                "farm: %s answered something else than JSON",
                mac.id,
                exc_info=True,
            )
            return MacHealth(ok=False, error="health answer is not the expected JSON")
        latency = int((time.perf_counter() - started) * 1000)
        return MacHealth(ok=answer.ok, iphones=answer.iphones, latency_ms=latency)
