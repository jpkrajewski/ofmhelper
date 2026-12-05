# Copyright (C) 2026 jpkrajewski

from typing import Annotated

from fastapi import APIRouter, Form, Query, Request
from fastapi.responses import Response

from ofmhelpers.features.jobs.schema import JobsQueued
from ofmhelpers.features.repurpose import service
from ofmhelpers.features.repurpose.constants import DEFAULT_COPIES
from ofmhelpers.features.repurpose.models import RepurposeSubmission, SpoofQuery
from ofmhelpers.features.repurpose.service import (
    FILES_PREFIX,
    PREFIX,
    TASK,
)
from ofmhelpers.web.access import Area
from ofmhelpers.web.dependencies import (
    Access,
    Actor,
    AssetsRoot,
    CurrentUser,
    OwnerId,
    Storage,
)
from ofmhelpers.web.idempotency import Idempotent, IdempotentRoute
from ofmhelpers.web.routers.task_helpers import FixedText, JobPage, add_job_routes
from ofmhelpers.web.templates_config import render

__all__ = ["DEFAULT_COPIES", "FILES_PREFIX", "TASK", "router"]

router = APIRouter(
    prefix=PREFIX,
    tags=["spoof"],
    dependencies=[Access(Area.REPURPOSE)],
    route_class=IdempotentRoute,
)


@router.get("")
def form(
    request: Request,
    query: Annotated[SpoofQuery, Query()],
    user: CurrentUser,
    storage: Storage,
    assets_root: AssetsRoot,
) -> Response:
    view = service.page_view(query, user, storage.uploads, assets_root)
    return render(request, "repurpose.html", dict(view))


@router.get("/cards/{job_id}")
def cards(
    request: Request,
    job_id: str,
    user: CurrentUser,
    storage: Storage,
) -> Response:
    return render(
        request,
        "_repurpose_cards.html",
        dict(service.cards_view(job_id, user, storage.uploads)),
    )


@router.post("/run", status_code=202, dependencies=[Idempotent])
def run(
    form: Annotated[RepurposeSubmission, Form()],
    actor: Actor,
    owner_id: OwnerId,
    assets_root: AssetsRoot,
) -> JobsQueued:
    return service.start(form, actor, owner_id, assets_root)


add_job_routes(
    router,
    JobPage(title="Spoof", back_url=PREFIX, back_label="spoof another video"),
    FixedText("Spoofing…"),
)
