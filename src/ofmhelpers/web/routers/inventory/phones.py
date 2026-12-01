# Copyright (C) 2026 jpkrajewski

import logging
from typing import Annotated
lazy from collections.abc import Iterator

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel

from ofmhelpers.db.devices.models import DeviceFields, LoginFields, PhoneQuery
from ofmhelpers.db.devices.schema import AssignAccount, PlaceLogin
from ofmhelpers.features.phones import service
from ofmhelpers.features.phones import workbook as phones_workbook
from ofmhelpers.features.phones.revisions import Revision, Revisions
from ofmhelpers.features.phones.service import LoginAdded
from ofmhelpers.utils.secrets.json_dump import model_json_dump
from ofmhelpers.web.access import Area
from ofmhelpers.web.dependencies import (
    Access,
    CurrentUser,
    OwnerId,
    Scope,
    Storage,
    Viewing,
    Zone,
)
from ofmhelpers.web.responses import NO_STORE
from ofmhelpers.web.templates_config import render

logger = logging.getLogger(__name__)


def _vault_reason() -> Iterator[None]:
    try:
        yield
    except service.SecretsUnreadableError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


VAULT_REASON = [Depends(_vault_reason)]


def _own_eyes(viewer: Viewing) -> None:
    if viewer.by is not None:
        raise HTTPException(
            status_code=403,
            detail="Passwords are shown only to their owner",
        )


SECRET = [Depends(_own_eyes), *VAULT_REASON]

router = APIRouter(
    prefix="/phones",
    tags=["phones"],
    dependencies=[Access(Area.PHONES)],
)


def _phone(device_id: int, scope: Scope, storage: Storage) -> service.Phone:
    folders = storage.uploads.folders
    return service.Phone(scope=scope, device_id=device_id, folders=folders)


def _login(login_id: int, scope: Scope) -> service.SavedLogin:
    return service.SavedLogin(scope=scope, login_id=login_id)


def _revision(revision_id: int, scope: Scope) -> Revision:
    return Revision(scope=scope, revision_id=revision_id)


Phone = Annotated[service.Phone, Depends(_phone)]
Login = Annotated[service.SavedLogin, Depends(_login)]
ThisRevision = Annotated[Revision, Depends(_revision)]


class _Created(BaseModel):
    id: int


class _Done(BaseModel):
    ok: bool = True


@router.get("")
def index(
    request: Request,
    query: Annotated[PhoneQuery, Query()],
    scope: Scope,
) -> Response:
    view = service.page_view(query, scope)
    return render(request, "phones.html", {"query": query, **dict(view)})


@router.get("/drawing.svg")
def drawing(model: str = "", color: str = "") -> Response:
    return Response(
        content=service.drawing(model, color),
        media_type="image/svg+xml",
        headers={"Cache-Control": "public, max-age=86400"},
    )


@router.get("/revisions", summary="History: the phones after each change")
def revisions(request: Request, scope: Scope) -> Response:
    return render(
        request,
        "_phone_revisions.html",
        {"revisions": Revisions(scope=scope).listed()},
    )


@router.get("/revisions/{revision_id}", summary="The phones as a revision left them")
def revision(
    request: Request,
    revision_id: int,
    at: ThisRevision,
    zone: Zone,
    viewer: Viewing,
) -> Response:
    found = at.view(zone.zone)
    return render(
        request,
        "phone_revision.html",
        {
            "revision_id": revision_id,
            "taken_at": found.taken_at,
            "devices": found.devices,
            "phoneless": found.phoneless,
            "secrets": viewer.by is None,
        },
    )


@router.get(
    "/revisions/{revision_id}/logins/{login_id}/secret",
    dependencies=SECRET,
    summary="A login's password as a revision left it",
)
def revision_secret(
    revision_id: int,
    login_id: int,
    at: ThisRevision,
    user: CurrentUser,
) -> Response:
    found = at.secret(login_id)
    reason = f"Login {login_id} of revision {revision_id} revealed by {user.email}"
    return _secret_answer(model_json_dump(found, reason))


@router.get(
    "/revisions/{revision_id}/export.xlsx",
    dependencies=SECRET,
    summary="The phones of a revision as Excel",
)
def revision_export(
    revision_id: int,
    at: ThisRevision,
    user: CurrentUser,
    zone: Zone,
) -> Response:
    book = at.export(zone.zone)
    logger.info(
        "Phones export of revision %s by %s: %s phones, %s logins",
        revision_id,
        user.email,
        book.phones,
        book.logins,
    )
    return _workbook_answer(book)


@router.get("/export.xlsx", dependencies=SECRET)
def export(scope: Scope, user: CurrentUser) -> Response:
    book = service.export(scope)
    logger.info(
        "Phones export by %s: %s phones, %s logins",
        user.email,
        book.phones,
        book.logins,
    )
    return _workbook_answer(book)


def _workbook_answer(book: service.Workbook) -> Response:
    disposition = f'attachment; filename="{book.name}"'
    return Response(
        content=book.content,
        media_type=phones_workbook.MEDIA_TYPE,
        headers={"Content-Disposition": disposition, **NO_STORE},
    )


def _secret_answer(content: str) -> Response:
    return Response(content=content, media_type="application/json", headers=NO_STORE)


@router.get("/logins/{login_id}/secret", dependencies=SECRET)
def secret(login_id: int, login: Login, user: CurrentUser) -> Response:
    found = login.secret()
    reason = f"Login {login_id} revealed by {user.email}"
    return _secret_answer(model_json_dump(found, reason))


@router.post("/add", status_code=201, dependencies=VAULT_REASON)
def add(body: DeviceFields, owner_id: OwnerId) -> _Created:
    return _Created(id=service.add(body, owner_id))


@router.post("/{device_id}", dependencies=VAULT_REASON)
def edit(body: DeviceFields, phone: Phone) -> _Done:
    phone.edit(body)
    return _Done()


@router.post("/{device_id}/retire")
def retire(phone: Phone) -> _Done:
    phone.retire()
    return _Done()


@router.post("/{device_id}/restore")
def restore(phone: Phone) -> _Done:
    phone.restore()
    return _Done()


@router.post("/{device_id}/delete")
def delete(phone: Phone) -> _Done:
    phone.delete()
    return _Done()


@router.post("/{device_id}/logins", status_code=201, dependencies=VAULT_REASON)
def add_login(body: LoginFields, phone: Phone) -> LoginAdded:
    return phone.add_login(body)


@router.post("/{device_id}/accounts", status_code=201, dependencies=VAULT_REASON)
def assign_account(body: AssignAccount, phone: Phone) -> LoginAdded:
    return phone.assign(body)


@router.post("/logins/{login_id}", dependencies=VAULT_REASON)
def edit_login(body: LoginFields, login: Login) -> _Done:
    login.edit(body)
    return _Done()


@router.put("/{device_id}/logins/{login_id}", summary="Put a saved login on a phone")
def place_login(login_id: int, body: PlaceLogin, phone: Phone) -> _Done:
    phone.place(login_id, body)
    return _Done()


@router.post("/{device_id}/logins/{login_id}/delete")
def remove_login(login_id: int, phone: Phone) -> _Done:
    phone.remove_login(login_id)
    return _Done()


@router.post("/logins/{login_id}/restore")
def restore_login(login: Login) -> _Done:
    login.restore()
    return _Done()
