# Copyright (C) 2026 jpkrajewski

from typing import Annotated
lazy from pathlib import Path

from fastapi import APIRouter, Form, Request
from fastapi.responses import Response

from ofmhelpers.features.jobs.schema import JobQueued
from ofmhelpers.features.uniqify import service
from ofmhelpers.features.uniqify.models import UniqifySubmission
from ofmhelpers.features.uniqify.service import run_uniqify as _run_uniqify
from ofmhelpers.web.access import Area
from ofmhelpers.web.dependencies import Access, Actor
from ofmhelpers.web.routers.task_helpers import (
    JobPage,
    ParamValue,
    add_job_routes,
    uploads_root,
)
from ofmhelpers.web.templates_config import render

__all__ = ["_run_uniqify", "router"]

router = APIRouter(
    prefix="/uniqify",
    tags=["uniqify"],
    dependencies=[Access(Area.UNIQIFY)],
)


def _upload_root() -> Path:
    return uploads_root() / "uniqify"


TASK = service.TASK

FILES_PREFIX = f"{router.prefix}/files"


@router.get("")
def form(request: Request, actor: Actor) -> Response:
    view = service.form_view(actor, FILES_PREFIX)
    return render(request, "uniqify.html", dict(view))


@router.post("/run", status_code=202)
def run(form: Annotated[UniqifySubmission, Form()], actor: Actor) -> JobQueued:
    return service.start(form, actor, _upload_root())


add_job_routes(
    router,
    JobPage(title="Uniqify", back_url="/uniqify", back_label="uniqify another video"),
    ParamValue("Rendering {} copies…", "copies"),
)
