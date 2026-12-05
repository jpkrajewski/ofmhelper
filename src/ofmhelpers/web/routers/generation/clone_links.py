# Copyright (C) 2026 jpkrajewski

from typing import Annotated

from fastapi import APIRouter, Depends, Form, Query, Request
from fastapi.responses import FileResponse, Response, StreamingResponse
from pydantic import BaseModel

from ofmhelpers.features.clone_links import service
from ofmhelpers.features.clone_links.constants import (
    CloneLinksTask,
    clone_links_constants,
)
from ofmhelpers.features.clone_links.job import run_clone_link
from ofmhelpers.features.clone_links.models import (
    CheckedLinks,
    CloneLinksForm,
    CloneLinksSubmission,
    PreviewsRequest,
    RecreateLinks,
)
from ofmhelpers.features.clone_links.page import form_view
from ofmhelpers.features.clone_links.service import (
    BatchStopped,
    Generate,
    Sent,
)
from ofmhelpers.features.jobs.schema import CloneQueued
from ofmhelpers.web.access import Area
from ofmhelpers.web.dependencies import (
    Access,
    Actor,
    AssetsRoot,
    Caller,
    CurrentUser,
    OwnerId,
    PaidFormFields,
    Scope,
    Storage,
    Viewing,
)
from ofmhelpers.web.gallery import Gallery, GalleryPageSize, GalleryParams
from ofmhelpers.web.responses import PRIVATE_FOR_A_DAY
from ofmhelpers.web.routers.generation.constants import generation_constants
from ofmhelpers.web.routers.task_helpers import FixedText, JobPage, add_job_routes
from ofmhelpers.web.templates_config import render, render_partial, render_polled

__all__ = ["router", "run_clone_link"]

router = APIRouter(
    prefix=clone_links_constants().prefix,
    tags=["clone-links"],
    dependencies=[Access(Area.CLONE_LINKS)],
)

gallery = Gallery({CloneLinksTask.RUN}, GalleryPageSize())


def _clone_links_form(
    paid_form: PaidFormFields,
    submitted: Annotated[CloneLinksSubmission, Form()],
) -> CloneLinksForm:
    return CloneLinksForm(paid_form=paid_form, submitted=submitted)


CloneLinksFormFields = Annotated[CloneLinksForm, Depends(_clone_links_form)]


class ReviewState(BaseModel):
    job_id: str
    settled: bool
    html: str


@router.post("/check")
def check(links: Annotated[str, Form()] = "") -> CheckedLinks:
    return CheckedLinks(links=service.read(links))


@router.post("/previews")
def previews(
    body: PreviewsRequest,
    user: CurrentUser,
    owner_id: OwnerId,
) -> StreamingResponse:
    found = service.previews(
        body.urls,
        body.provider,
        body.resolution,
        user.id,
        owner_id,
    )
    return StreamingResponse(
        (p.model_dump_json() + "\n" for p in found),
        media_type="application/x-ndjson",
        headers=generation_constants().unbuffered,
    )


@router.get("/thumb/{key}")
def thumb(key: str, owner_id: OwnerId) -> FileResponse:
    return FileResponse(
        service.cover(key, owner_id),
        media_type="image/webp",
        headers=PRIVATE_FOR_A_DAY,
    )


def _queued(sent: Sent, user_id: int) -> CloneQueued:
    html = "".join(
        render_partial("_clone_links_card.html", {"job": card})
        for card in service.cards(list(reversed(sent.jobs)), user_id)
    )
    job_ids = []
    for job in sent.jobs:
        job_ids.append(job.id)
    return CloneQueued(job_ids=job_ids, html=html, batch=sent.batch)


@router.post("/run", status_code=202)
def run(
    form: CloneLinksFormFields,
    user: CurrentUser,
    actor: Actor,
    owner_id: OwnerId,
    assets_root: AssetsRoot,
) -> CloneQueued:
    generate = Generate(
        actor=actor,
        user_id=user.id,
        owner_id=owner_id,
        assets_root=assets_root,
        run=run_clone_link,
    )
    return _queued(generate.start(form), user.id)


@router.get("")
def form(
    request: Request,
    user: CurrentUser,
    caller: Caller,
    scope: Scope,
    storage: Storage,
) -> Response:
    first = gallery.page(caller.viewer)
    return render(
        request,
        "clone_links.html",
        {
            "gallery": service.cards(first.jobs, scope),
            "next_offset": first.next_offset,
            "hidden_count": gallery.hidden_count(caller.viewer),
            "api_keys": caller.api_keys,
            **dict(form_view(caller.actor, user.id, storage.space)),
        },
    )


@router.get("/gallery")
def gallery_page(
    request: Request,
    scope: Scope,
    viewer: Viewing,
    query: GalleryParams,
) -> Response:
    found = gallery.page(viewer, query)
    return render(
        request,
        "clone_links_gallery_fragment.html",
        {
            "gallery": service.cards(found.jobs, scope),
            "next_offset": found.next_offset,
        },
    )


@router.get("/gallery/latest")
def gallery_latest(request: Request, viewer: Viewing, scope: Scope) -> Response:
    return render_polled(
        request,
        "clone_links_gallery_fragment.html",
        {
            "gallery": service.cards(gallery.page(viewer).jobs, scope),
            "next_offset": None,
        },
    )


@router.get("/recreate/{job_id}")
def recreate_links(job_id: str, actor: Actor) -> RecreateLinks:
    return service.recreate(job_id, actor)


@router.post("/stop/{job_id}")
def stop(job_id: str, actor: Actor) -> BatchStopped:
    return service.stop(job_id, actor)


@router.get("/reviews")
def reviews(
    job: Annotated[list[str], Query(max_length=200)],
    actor: Actor,
    scope: Scope,
) -> list[ReviewState]:
    review_states: list[ReviewState] = []
    for card in service.cards_of(job, actor, scope):
        review_states.append(
            ReviewState(
                job_id=card.job_id,
                settled=card.review_settled,
                html=render_partial("_clone_from_link.html", {"job": card}),
            ),
        )
    return review_states


add_job_routes(
    router,
    JobPage(
        title=clone_links_constants().label,
        back_url="/clone-links",
        back_label="clone more",
        show_inputs=True,
    ),
    FixedText("Generating video… this can take a few minutes."),
)
