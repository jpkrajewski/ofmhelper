# Copyright (C) 2026 jpkrajewski

import logging
import posixpath
from datetime import UTC, datetime
from http import HTTPStatus
from urllib.parse import quote, unquote

from ofmhelpers.config import settings
from ofmhelpers.db.farm_audit.schema import FarmAuditEntry
from ofmhelpers.db.farm_macs.schema import MacGate, MacStatus
from ofmhelpers.features.farm.cache import TtlCache
from ofmhelpers.features.farm.constants import farm_constants
from ofmhelpers.features.farm.origins import Origins
from ofmhelpers.features.farm.schema import (
    AdminInfo,
    GateAnswer,
    Identity,
    MacTarget,
    Seat,
    SeatWindow,
)
from ofmhelpers.features.farm.ticket import TicketRequest, Tickets
from ofmhelpers.features.farm.tokens import keyed_hash
lazy from ofmhelpers.db.farm_audit.repository import FarmAuditRepository
lazy from ofmhelpers.db.farm_macs.repository import FarmMacRepository
lazy from ofmhelpers.db.farm_sessions.repository import FarmSessionRepository
lazy from ofmhelpers.db.farm_sessions.schema import FarmSession
lazy from ofmhelpers.features.farm.admins import AdminDirectory
lazy from ofmhelpers.features.farm.models import GateRequest

logger = logging.getLogger(__name__)


def _no_session() -> Seat:
    return Seat(id_hash="", valid=False)


def _target(original_uri: str) -> MacTarget | None:
    found = farm_constants().mac_uri.fullmatch(original_uri)
    if found is None:
        return None
    rest = found.group(2) or "/"
    decoded = unquote(rest)
    if "\\" in decoded or ".." in decoded.split("/"):
        return None
    normal = posixpath.normpath(decoded)
    if normal.startswith("//"):
        normal = "/" + normal.lstrip("/")
    if decoded.endswith("/") and not normal.endswith("/"):
        normal += "/"
    return MacTarget(mac_id=found.group(1), path=normal)


class FarmGate:
    def __init__(
        self,
        sessions: FarmSessionRepository,
        macs: FarmMacRepository,
        audit: FarmAuditRepository,
        admins: AdminDirectory,
        tickets: Tickets,
    ) -> None:
        self._sessions = sessions
        self._macs = macs
        self._audit = audit
        self._admins = admins
        self._tickets = tickets
        size = farm_constants().cache_size
        self._seats: TtlCache[Seat] = TtlCache(size)
        self._gates: TtlCache[MacGate | None] = TtlCache(size)

    def check(self, request: GateRequest) -> GateAnswer:
        target = _target(request.original_uri)
        if target is None:
            return GateAnswer(status=HTTPStatus.FORBIDDEN)
        now = datetime.now(UTC)
        seat = self._seat(request.session_cookie, now)
        if not seat.valid:
            return GateAnswer(status=HTTPStatus.UNAUTHORIZED)
        if not seat.admin:
            return GateAnswer(status=HTTPStatus.FORBIDDEN)
        origins = Origins()
        needs_origin = origins.needs_origin(request.method, socket=request.socket)
        if needs_origin and not origins.is_farm(request.origin):
            logger.warning(
                "farm: refused %s %s for %s, origin %s",
                request.method,
                target.mac_id,
                seat.email,
                request.origin,
            )
            return GateAnswer(status=HTTPStatus.FORBIDDEN)
        mac = self._mac(target.mac_id)
        if mac is None or mac.status != MacStatus.ACTIVE:
            return GateAnswer(status=HTTPStatus.FORBIDDEN)
        if needs_origin:
            logger.info(
                "farm: audit user %s %s %s %s websocket=%s from %s",
                seat.user_id,
                request.method,
                target.mac_id,
                target.path,
                request.socket,
                request.client_address,
            )
            self._audit.add(
                FarmAuditEntry(
                    user_email=seat.email,
                    mac_id=target.mac_id,
                    method=request.method,
                    path=target.path,
                    client_address=request.client_address,
                    websocket=request.socket,
                ),
            )
        ticket = self._tickets.admin(
            TicketRequest(
                mac_id=target.mac_id,
                key=mac.ticket_key,
                method=request.method,
                path=target.path,
                now=now,
            ),
            Identity(email=seat.email, name=seat.name),
            seat.id_hash,
            request.client_address,
        )
        return GateAnswer(
            status=HTTPStatus.OK,
            upstream=farm_constants().upstream_prefix + target.mac_id.replace("-", "_"),
            ticket=ticket,
            user=quote(seat.email),
        )

    def seat(self, cookie: str | None) -> Seat:
        return self._seat(cookie, datetime.now(UTC))

    def sign_out(self, cookie: str | None) -> None:
        if not cookie:
            return
        id_hash = keyed_hash(cookie)
        self._sessions.revoke(id_hash, datetime.now(UTC))
        self._seats.forget(id_hash)

    def forget_all(self) -> None:
        self._seats.clear()
        self._gates.clear()

    def forget_mac(self, mac_id: str) -> None:
        self._gates.forget(mac_id)

    def _mac(self, mac_id: str) -> MacGate | None:
        cached = self._gates.get(mac_id, settings.farm.gate_cache_s)
        if cached is not None:
            return cached.value
        found = self._macs.gate(mac_id)
        self._gates.put(mac_id, found)
        return found

    def _seat(self, cookie: str | None, now: datetime) -> Seat:
        if not cookie:
            return _no_session()
        id_hash = keyed_hash(cookie)
        cached = self._seats.get(id_hash, settings.farm.gate_cache_s)
        seat = cached.value if cached is not None else self._load(id_hash, now)
        if cached is None:
            self._seats.put(id_hash, seat)
        if not seat.valid or not self._alive(seat, now):
            self._seats.forget(id_hash)
            return _no_session()
        touched = self._touched(seat, now)
        if touched is seat:
            return seat
        if not touched.valid:
            self._seats.forget(id_hash)
            return _no_session()
        self._seats.put(id_hash, touched)
        return touched

    def _alive(self, seat: Seat, now: datetime) -> bool:
        window = seat.window
        if window is None:
            return False
        idle_s = (now - window.last_seen_at).total_seconds()
        return now < window.expires_at and idle_s < settings.farm.session_idle_s

    def _touched(self, seat: Seat, now: datetime) -> Seat:
        window = seat.window
        if window is None:
            return seat
        if (now - window.last_seen_at).total_seconds() < settings.farm.session_touch_s:
            return seat
        self._sessions.touch(seat.id_hash, now)
        return self._load(seat.id_hash, now)

    def _ended(self, session: FarmSession, admin: AdminInfo | None) -> bool:
        if admin is None:
            return False
        if session.credential_stamp != admin.credential_stamp:
            return True
        ended = admin.sessions_ended_at
        return ended is not None and session.created_at.timestamp() <= ended

    def _load(self, id_hash: str, now: datetime) -> Seat:
        session = self._sessions.get(id_hash)
        if session is None or session.revoked_at is not None:
            return Seat(id_hash=id_hash, valid=False)
        admin = self._admins.admin(session.user_id)
        if self._ended(session, admin):
            logger.info("farm: a session ended with the main-site sign-out")
            return Seat(id_hash=id_hash, valid=False)
        seat = Seat(
            id_hash=id_hash,
            valid=True,
            admin=admin is not None,
            user_id=session.user_id,
            email=admin.email if admin is not None else "",
            name=admin.name if admin is not None else "",
            window=SeatWindow.model_validate(session, from_attributes=True),
        )
        return seat if self._alive(seat, now) else Seat(id_hash=id_hash, valid=False)
