# Copyright (C) 2026 jpkrajewski

import shutil
from typing import Annotated

from fastapi import APIRouter, Form, Query, Request
from fastapi.responses import FileResponse, Response
from starlette.background import BackgroundTask

from ofmhelpers.features.jobs.schema import JobQueued
from ofmhelpers.features.viral import page as viral_page
from ofmhelpers.features.viral.page import run_viral
from ofmhelpers.web.access import Area
from ofmhelpers.web.dependencies import Access, Actor
from ofmhelpers.web.routers.task_helpers import (
    JobPage,
    ParamValue,
    add_job_routes,
    uploads_root,
)
from ofmhelpers.web.templates_config import render

__all__ = ["TASK", "router", "run_viral"]

TASK = viral_page.TASK
LABEL = "Viral"

router = APIRouter(prefix="/viral", tags=["viral"], dependencies=[Access(Area.VIRAL)])

_FILES = f"{router.prefix}/files"

JobQuery = Annotated[str | None, Query(max_length=32)]


@router.get("")
def page(request: Request, actor: Actor, job: JobQuery = None) -> Response:
    view = viral_page.page_view(actor, job, _FILES)
    return render(request, "viral.html", dict(view))


@router.post("/run", status_code=202)
def run(actor: Actor, profile: Annotated[str, Form()] = "") -> JobQueued:
    return viral_page.start(profile, actor)


@router.get("/zip/{job_id}")
def download_all(job_id: str, actor: Actor) -> FileResponse:
    made = viral_page.archive(job_id, actor, uploads_root() / "viral-zips")
    return FileResponse(
        made.path,
        media_type="application/zip",
        filename=made.path.name,
        background=BackgroundTask(shutil.rmtree, made.folder, ignore_errors=True),
    )


add_job_routes(
    router,
    JobPage(title=LABEL, back_url="/viral", back_label="search another profile"),
    ParamValue("Finding @{}'s viral reels…", "profile"),
)
