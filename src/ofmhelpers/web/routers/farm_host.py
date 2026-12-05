# Copyright (C) 2026 jpkrajewski

from typing import Annotated

from fastapi import APIRouter, Cookie, Depends, Header, HTTPException, Query
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from ofmhelpers.config import settings
from ofmhelpers.features.farm.constants import farm_constants
from ofmhelpers.features.farm.models import EnrolRequest
from ofmhelpers.features.farm.origins import Origins
from ofmhelpers.features.farm.schema import EnrolResponse
from ofmhelpers.web.dependencies import ClientAddress, FarmServices
from ofmhelpers.web.responses import NO_STORE
from ofmhelpers.web.templates_config import render_partial

router = APIRouter(tags=["farm-host"])


def _browser_origin(origin: Annotated[str | None, Header()] = None) -> None:
    if not Origins().farm_write_allowed(origin, browser=True):
        raise HTTPException(status_code=403, detail="Wrong origin")


def _enrol_origin(origin: Annotated[str | None, Header()] = None) -> None:
    if not Origins().farm_write_allowed(origin, browser=False):
        raise HTTPException(status_code=403, detail="Wrong origin")


SessionCookie = Annotated[str | None, Cookie(alias=farm_constants().cookie)]


@router.get("/", summary="The Macs, read only")
def portal(farm: FarmServices, session_cookie: SessionCookie = None) -> Response:
    view = farm.portal(session_cookie)
    if not view.signed_in:
        return RedirectResponse(url="/login", status_code=302)
    if not view.admin:
        raise HTTPException(status_code=403, detail="Admins only")
    page = render_partial(
        "farm_portal.html",
        {"views": view.views, "email": view.email},
    )
    return HTMLResponse(page, headers=dict(NO_STORE))


@router.get("/login", summary="Sign in happens on the main site")
def login() -> Response:
    target = (
        f"{settings.web.base_url.rstrip('/')}/login?next={farm_constants().admin_next}"
    )
    return RedirectResponse(url=target, status_code=302)


@router.get("/_farm/handoff", summary="Exchange a handoff code for a farm session")
def handoff(
    address: ClientAddress,
    farm: FarmServices,
    code: Annotated[str, Query(min_length=16, max_length=200)],
    user_agent: Annotated[str, Header()] = "",
) -> Response:
    started = farm.sessions.start(code, address, user_agent)
    if started is None:
        raise HTTPException(status_code=403, detail="This link is no longer valid")
    response = RedirectResponse(url=f"/m/{started.mac_id}/", status_code=302)
    response.set_cookie(
        key=farm_constants().cookie,
        value=started.cookie.get_secret_value(),
        max_age=started.max_age_s,
        path="/",
        secure=True,
        httponly=True,
        samesite="strict",
    )
    response.headers.update(NO_STORE)
    return response


@router.post(
    "/logout",
    summary="End the farm session",
    status_code=204,
    dependencies=[Depends(_browser_origin)],
)
def logout(farm: FarmServices, session_cookie: SessionCookie = None) -> Response:
    farm.gate.sign_out(session_cookie)
    response = Response(status_code=204)
    response.delete_cookie(
        key=farm_constants().cookie,
        path="/",
        secure=True,
        httponly=True,
        samesite="strict",
    )
    return response


@router.post(
    "/_farm/enroll",
    summary="A Mac joins with its enrolment code",
    dependencies=[Depends(_enrol_origin)],
)
def enroll(
    address: ClientAddress,
    farm: FarmServices,
    body: EnrolRequest,
) -> EnrolResponse:
    return farm.enroller.enrol(body, address)
