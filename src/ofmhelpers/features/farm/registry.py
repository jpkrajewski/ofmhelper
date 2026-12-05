# Copyright (C) 2026 jpkrajewski

import logging
from datetime import UTC, datetime, timedelta

from ofmhelpers.config import settings
from ofmhelpers.db.farm_macs.schema import MacStatus, NewMac
from ofmhelpers.features.farm.constants import farm_constants
from ofmhelpers.features.farm.models import AddedMac, MacView
from ofmhelpers.features.farm.schema import (
    FarmState,
    FarmStateMac,
    MacName,
)
from ofmhelpers.features.farm.tokens import keyed_hash, new_secret, new_ticket_key
from ofmhelpers.features.refusals import NotFoundError
lazy from ofmhelpers.db.farm_macs.repository import FarmMacRepository
lazy from ofmhelpers.features.farm.gate import FarmGate
lazy from ofmhelpers.features.farm.transports import Transport

logger = logging.getLogger(__name__)


class MacRegistry:
    def __init__(
        self,
        macs: FarmMacRepository,
        gate: FarmGate,
        transport: Transport,
    ) -> None:
        self._macs = macs
        self._gate = gate
        self._transport = transport

    def add(self, name: MacName) -> AddedMac:
        code = new_secret(farm_constants().code_bytes)
        expires = datetime.now(UTC) + timedelta(seconds=settings.farm.enrol_ttl_s)
        mac = self._macs.add(
            NewMac(
                name=name.name,
                transport=self._transport.kind,
                ticket_key=new_ticket_key(),
                code_hash=keyed_hash(code),
                code_expires_at=expires,
            ),
        )
        logger.info("farm: %s added as %s", mac.id, mac.name)
        command = f"./remote.sh join https://{settings.farm.host} {code}"
        return AddedMac(mac=mac, code=code, command=command)

    def revoke(self, mac_id: str) -> None:
        mac = self._macs.revoke(mac_id, datetime.now(UTC))
        self._gate.forget_mac(mac_id)
        if mac is None and self._macs.get(mac_id) is None:
            msg = "No such Mac"
            raise NotFoundError(msg)
        logger.info("farm: %s revoked", mac_id)

    def rename(self, mac_id: str, name: MacName) -> None:
        if self._macs.rename(mac_id, name.name) is None:
            msg = "No such Mac"
            raise NotFoundError(msg)

    def views(self) -> list[MacView]:
        now = datetime.now(UTC)
        views: list[MacView] = []
        for listing in self._macs.all_listed():
            mac = listing.mac
            health = mac.health
            views.append(
                MacView(
                    mac=mac,
                    tampered=listing.tampered,
                    online=not listing.tampered
                    and mac.online(now, settings.farm.online_within_s),
                    upstream=self._transport.upstream(mac),
                    iphones=None
                    if listing.tampered or health is None
                    else health.iphones,
                ),
            )
        return views

    def state(self) -> FarmState:
        macs: list[FarmStateMac] = []
        for mac in self._macs.listed():
            if mac.status == MacStatus.PENDING:
                continue
            macs.append(
                FarmStateMac(mac=mac, upstream=self._transport.upstream(mac)),
            )
        return FarmState(macs=macs)
