# Copyright (C) 2026 jpkrajewski

from ofmhelpers.db.farm_audit.repository import FarmAuditRepository
from ofmhelpers.db.farm_keys.secret import FarmSecret
from ofmhelpers.db.farm_macs.repository import FarmMacRepository
from ofmhelpers.db.farm_sessions.repository import FarmSessionRepository
from ofmhelpers.features.farm.admins import StoredAdmins
from ofmhelpers.features.farm.cleanup import FarmCleanup
from ofmhelpers.features.farm.enrolment import Enroller
from ofmhelpers.features.farm.gate import FarmGate
from ofmhelpers.features.farm.health import HealthPoller, HttpxMacHttp
from ofmhelpers.features.farm.models import Portal
from ofmhelpers.features.farm.registry import MacRegistry
from ofmhelpers.features.farm.sessions import FarmSessions
from ofmhelpers.features.farm.ticket import Tickets
from ofmhelpers.features.farm.transports import WireGuardTransport


class Farm:
    def __init__(
        self,
        gate: FarmGate,
        registry: MacRegistry,
        sessions: FarmSessions,
        enroller: Enroller,
    ) -> None:
        self.gate = gate
        self.registry = registry
        self.sessions = sessions
        self.enroller = enroller

    def portal(self, cookie: str | None) -> Portal:
        seat = self.gate.seat(cookie)
        if not seat.valid:
            return Portal(signed_in=False, admin=False)
        if not seat.admin:
            return Portal(signed_in=True, admin=False, email=seat.email)
        return Portal(
            signed_in=True,
            admin=True,
            email=seat.email,
            views=self.registry.views(),
        )


def build_farm() -> Farm:
    macs = FarmMacRepository(FarmSecret())
    sessions = FarmSessionRepository()
    transport = WireGuardTransport()
    admins = StoredAdmins()
    gate = FarmGate(
        sessions=sessions,
        macs=macs,
        audit=FarmAuditRepository(),
        admins=admins,
        tickets=Tickets(),
    )
    return Farm(
        gate=gate,
        registry=MacRegistry(macs=macs, gate=gate, transport=transport),
        sessions=FarmSessions(sessions=sessions, macs=macs, admins=admins),
        enroller=Enroller(macs=macs, transport=transport),
    )


def build_poller() -> HealthPoller:
    return HealthPoller(
        macs=FarmMacRepository(FarmSecret()),
        transport=WireGuardTransport(),
        tickets=Tickets(),
        http=HttpxMacHttp(),
    )


def build_cleanup() -> FarmCleanup:
    return FarmCleanup(
        macs=FarmMacRepository(FarmSecret()),
        sessions=FarmSessionRepository(),
        audit=FarmAuditRepository(),
    )
