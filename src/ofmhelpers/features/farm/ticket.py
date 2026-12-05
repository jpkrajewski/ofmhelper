# Copyright (C) 2026 jpkrajewski

import hashlib
import hmac
import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, SecretStr

from ofmhelpers.config import settings
from ofmhelpers.features.farm.constants import farm_constants
from ofmhelpers.features.farm.errors import TicketKeyError
from ofmhelpers.features.farm.schema import Identity, TicketClaims, TicketRole
from ofmhelpers.features.farm.tokens import decode, encode


class TicketRequest(BaseModel):
    model_config = ConfigDict(frozen=True)

    mac_id: str
    key: SecretStr
    method: str
    path: str
    now: datetime


class Tickets:
    def admin(
        self,
        request: TicketRequest,
        identity: Identity,
        id_hash: str,
        client_address: str,
    ) -> str:
        return self._sign(
            request,
            self._claims(
                request,
                role=TicketRole.ADMIN,
                identity=identity,
                sid=id_hash[: farm_constants().sid_chars],
                client_address=client_address,
            ),
        )

    def monitor(self, request: TicketRequest) -> str:
        constants = farm_constants()
        return self._sign(
            request,
            self._claims(
                request,
                role=TicketRole.MONITOR,
                identity=Identity(
                    email=TicketRole.MONITOR,
                    name=constants.monitor_name,
                ),
                sid=TicketRole.MONITOR,
                client_address=constants.monitor_address,
            ),
        )

    def _claims(
        self,
        request: TicketRequest,
        role: TicketRole,
        identity: Identity,
        sid: str,
        client_address: str,
    ) -> TicketClaims:
        constants = farm_constants()
        issued = int(request.now.timestamp())
        return TicketClaims(
            iss=constants.issuer,
            aud=request.mac_id,
            sub=identity.email,
            name=identity.name,
            role=role,
            models=[constants.all_models],
            iat=issued,
            exp=issued + settings.farm.ticket_ttl_s,
            jti=uuid.uuid4().hex,
            htm=request.method,
            htu=request.path,
            sid=sid,
            ip=client_address,
        )

    def _sign(self, request: TicketRequest, claims: TicketClaims) -> str:
        header = encode(
            b'{"alg":"HS256","typ":"JWT","kid":"' + request.mac_id.encode() + b'"}',
        )
        payload = encode(claims.model_dump_json().encode())
        signed = f"{header}.{payload}"
        key = decode(request.key.get_secret_value())
        if len(key) != farm_constants().token_bytes:
            msg = "A Mac ticket key has the wrong length"
            raise TicketKeyError(msg)
        digest = hmac.new(
            key,
            signed.encode(),
            hashlib.sha256,
        ).digest()
        return f"{signed}.{encode(digest)}"
