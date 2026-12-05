# Copyright (C) 2026 jpkrajewski

import base64
import binascii
import logging
from abc import ABC, abstractmethod
from typing import override

from ofmhelpers.config import settings
from ofmhelpers.db.farm_macs.schema import Mac, TransportKind
from ofmhelpers.features.farm.constants import farm_constants
from ofmhelpers.features.farm.schema import WireGuardAnswer

logger = logging.getLogger(__name__)


class Transport(ABC):
    kind: TransportKind

    @abstractmethod
    def upstream(self, mac: Mac) -> str: ...

    @abstractmethod
    def valid_key(self, public_key: str | None) -> bool: ...

    @abstractmethod
    def answer(self, mac: Mac) -> WireGuardAnswer: ...


class WireGuardTransport(Transport):
    kind = TransportKind.WIREGUARD

    def _tunnel_address(self, mac: Mac) -> str:
        return f"{settings.farm.wg_subnet_prefix}.{mac.seq + 1}"

    @override
    def upstream(self, mac: Mac) -> str:
        return f"{self._tunnel_address(mac)}:{settings.farm.mac_port}"

    @override
    def valid_key(self, public_key: str | None) -> bool:
        if public_key is None:
            return False
        constants = farm_constants()
        if constants.wireguard_key.fullmatch(public_key) is None:
            return False
        try:
            raw = base64.b64decode(public_key, validate=True)
        except binascii.Error:
            logger.warning("farm: a public key is not valid base64", exc_info=True)
            return False
        return len(raw) == constants.wireguard_key_bytes

    @override
    def answer(self, mac: Mac) -> WireGuardAnswer:
        farm = settings.farm
        tunnel = self._tunnel_address(mac)
        return WireGuardAnswer(
            address=f"{tunnel}/32",
            listen_ip=tunnel,
            server_public_key=farm.wg_server_public_key,
            endpoint=farm.wg_endpoint,
            allowed_ips=f"{farm.wg_subnet_prefix}.1/32",
            keepalive=farm.wg_keepalive_s,
        )
