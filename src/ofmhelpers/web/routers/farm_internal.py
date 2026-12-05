# Copyright (C) 2026 jpkrajewski

import hmac
from typing import Annotated

from fastapi import APIRouter, Cookie, Depends, Header, HTTPException, Response
from pydantic import BaseModel

from ofmhelpers.config import settings
from ofmhelpers.features.farm.constants import farm_constants
from ofmhelpers.features.farm.models import FarmState, GateRequest
from ofmhelpers.web.dependencies import FarmServices


def _internal_token(
    x_internal_token: Annotated[str | None, Header()] = None,
) -> None:
    expected = settings.farm.internal_token
    if expected is None or not x_internal_token:
        raise HTTPException(status_code=403, detail="Not available")
    given = x_internal_token.encode()
    if not hmac.compare_digest(given, expected.get_secret_value().encode()):
        raise HTTPException(status_code=403, detail="Not available")


router = APIRouter(
    prefix="/internal/farm",
    tags=["farm-internal"],
    dependencies=[Depends(_internal_token)],
)


class GateHeaders(BaseModel):
    x_original_uri: str = ""
    x_original_method: str = "GET"
    x_real_ip: str = ""
    origin: str | None = None
    upgrade: str | None = None


@router.get("/auth", summary="nginx auth_request for /m/<mac-id>/...")
def auth(
    farm: FarmServices,
    headers: Annotated[GateHeaders, Header()],
    session_cookie: Annotated[
        str | None,
        Cookie(alias=farm_constants().cookie),
    ] = None,
) -> Response:
    answer = farm.gate.check(
        GateRequest(
            original_uri=headers.x_original_uri,
            method=headers.x_original_method.upper(),
            session_cookie=session_cookie,
            origin=headers.origin,
            upgrade=headers.upgrade,
            client_address=headers.x_real_ip,
        ),
    )
    granted: dict[str, str] = {}
    if answer.upstream is not None and answer.ticket is not None:
        granted["X-Farm-Upstream"] = answer.upstream
        granted["X-Farm-Ticket"] = answer.ticket
        granted["X-Farm-User"] = answer.user or ""
    return Response(status_code=answer.status, headers=granted)


@router.get("/state", summary="Macs, upstreams and keys for farm-sync")
def state(farm: FarmServices) -> FarmState:
    return farm.registry.state()
