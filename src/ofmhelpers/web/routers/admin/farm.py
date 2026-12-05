# Copyright (C) 2026 jpkrajewski

from typing import Annotated

from fastapi import APIRouter, Depends, Form, Header, HTTPException, Path, Request
from fastapi.responses import RedirectResponse, Response

from ofmhelpers.features.farm.models import AddedMac
from ofmhelpers.features.farm.origins import Origins
from ofmhelpers.features.farm.schema import MacName
from ofmhelpers.web.access import Area
from ofmhelpers.web.dependencies import (
    Access,
    CurrentUser,
    FarmServices,
    OwnSession,
)
from ofmhelpers.web.responses import see_other
from ofmhelpers.web.routers.admin.constants import admin_constants
from ofmhelpers.web.templates_config import render


def _same_origin(
    request: Request,
    origin: Annotated[str | None, Header()] = None,
) -> None:
    origins = Origins()
    if origins.is_write(request.method) and not origins.admin_write_allowed(origin):
        raise HTTPException(status_code=403, detail="Wrong origin")


router = APIRouter(
    prefix="/admin/farm",
    tags=["farm"],
    dependencies=[Access(Area.FARM), OwnSession, Depends(_same_origin)],
)

MacId = Annotated[str, Path(pattern=r"^[a-z0-9][a-z0-9-]{0,31}$")]


def _page(
    request: Request,
    farm: FarmServices,
    added: AddedMac | None = None,
    status_code: int = 200,
) -> Response:
    response = render(
        request,
        "farm.html",
        {"views": farm.registry.views(), "added": added},
        status_code=status_code,
    )
    response.headers.update(admin_constants().private)
    return response


@router.get("", summary="The Macs and their state")
def index(request: Request, farm: FarmServices) -> Response:
    return _page(request, farm)


@router.post("/macs", summary="Add a Mac and get its one-hour enrolment command")
def add(
    request: Request,
    farm: FarmServices,
    name: Annotated[MacName, Form()],
) -> Response:
    return _page(request, farm, added=farm.registry.add(name), status_code=201)


@router.post("/macs/{mac_id}/revoke", summary="Revoke a Mac")
def revoke(mac_id: MacId, farm: FarmServices) -> Response:
    farm.registry.revoke(mac_id)
    return see_other("/admin/farm")


@router.post("/macs/{mac_id}/name", summary="Rename a Mac")
def rename(
    mac_id: MacId,
    farm: FarmServices,
    name: Annotated[MacName, Form()],
) -> Response:
    farm.registry.rename(mac_id, name)
    return see_other("/admin/farm")


@router.get("/open/{mac_id}", summary="Open a Mac's dashboard on the farm host")
def open_mac(mac_id: MacId, farm: FarmServices, user: CurrentUser) -> Response:
    url = farm.sessions.handoff_url(user.id, mac_id)
    return RedirectResponse(url=url, status_code=302)
