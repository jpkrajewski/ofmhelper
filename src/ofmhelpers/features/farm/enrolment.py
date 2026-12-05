# Copyright (C) 2026 jpkrajewski

import logging
from datetime import UTC, datetime

from ofmhelpers.cache.rate_limit import hit
from ofmhelpers.config import settings
from ofmhelpers.db.farm_macs.errors import DuplicateKeyError
from ofmhelpers.db.farm_macs.schema import Enrolment
from ofmhelpers.features.farm.constants import farm_constants
from ofmhelpers.features.farm.errors import EnrolRateLimitedError, EnrolRefusedError
from ofmhelpers.features.farm.schema import EnrolResponse
from ofmhelpers.features.farm.tokens import keyed_hash
lazy from ofmhelpers.db.farm_macs.repository import FarmMacRepository
lazy from ofmhelpers.features.farm.models import EnrolRequest
lazy from ofmhelpers.features.farm.transports import Transport

logger = logging.getLogger(__name__)


class Enroller:
    def __init__(self, macs: FarmMacRepository, transport: Transport) -> None:
        self._macs = macs
        self._transport = transport

    def enrol(self, request: EnrolRequest, client_address: str) -> EnrolResponse:
        constants = farm_constants()
        count = hit(constants.enrol_bucket, client_address, constants.enrol_window_s)
        if count > settings.farm.enrol_per_minute:
            logger.warning("farm: enrolment rate limit hit by %s", client_address)
            raise EnrolRateLimitedError
        if request.transport != self._transport.kind:
            logger.warning(
                "farm: enrolment with transport %s refused",
                request.transport,
            )
            raise EnrolRefusedError
        if not self._transport.valid_key(request.public_key):
            logger.warning("farm: enrolment with a malformed public key refused")
            raise EnrolRefusedError
        try:
            enrolled = self._macs.redeem(
                Enrolment(
                    code_hash=keyed_hash(request.code),
                    transport=request.transport,
                    public_key=request.public_key,
                    now=datetime.now(UTC),
                ),
            )
        except DuplicateKeyError as exc:
            logger.warning("farm: enrolment refused, public key already in use")
            raise EnrolRefusedError from exc
        if enrolled is None:
            logger.warning("farm: enrolment code refused (unknown, used or expired)")
            raise EnrolRefusedError
        logger.info("farm: %s enrolled (%s)", enrolled.mac.id, request.farm_version)
        answer = self._transport.answer(enrolled.mac)
        return EnrolResponse(
            mac_id=enrolled.mac.id,
            ticket_key=enrolled.ticket_key.get_secret_value(),
            gateway=f"https://{settings.farm.host}",
            transport=answer,
        )
