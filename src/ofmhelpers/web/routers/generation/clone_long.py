# Copyright (C) 2026 jpkrajewski

from typing import Annotated

from fastapi import APIRouter, Depends, Form, Path, Query, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field

from ofmhelpers.features.clone_long import page as clone_long
from ofmhelpers.features.clone_long.constants import CloneLongTask, clone_long_constants
from ofmhelpers.features.clone_long.models import LongCloneForm, LongCloneSubmission
from ofmhelpers.features.forms import FormModel, Stripped
from ofmhelpers.web.access import Area
from ofmhelpers.web.dependencies import (
    Access,
    Caller,
    LongClones,
    PaidFormFields,
    Viewing,
)
from ofmhelpers.web.gallery import Gallery, GalleryPageSize, GalleryParams
from ofmhelpers.web.idempotency import Idempotent, IdempotentRoute
from ofmhelpers.web.responses import NO_STORE
from ofmhelpers.web.routers.task_helpers import FixedText, JobPage, add_job_routes
from ofmhelpers.web.templates_config import render

__all__ = ["router"]

router = APIRouter(
    prefix=clone_long_constants().prefix,
    tags=["clone-long"],
    dependencies=[Access(Area.CLONE_LONG)],
    route_class=IdempotentRoute,
)

gallery = Gallery({CloneLongTask.RUN}, GalleryPageSize())

JobId = Annotated[str, Path(pattern=r"^[0-9a-f]{8,32}$")]


def _long_clone_form(
    paid_form: PaidFormFields,
    submitted: Annotated[LongCloneSubmission, Form()],
) -> LongCloneForm:
    return LongCloneForm(paid_form=paid_form, submitted=submitted)


LongCloneFormFields = Annotated[LongCloneForm, Depends(_long_clone_form)]


class PieceForm(FormModel):
    index: int = Field(ge=0)
    regenerate: int | None = Field(default=None, ge=1)
    api_key: Stripped = ""


class LongCloneQueued(BaseModel):
    job_id: str


@router.get("")
def page(
    request: Request,
    caller: Caller,
    video: Annotated[list[str] | None, Query()] = None,
) -> Response:
    first = gallery.page(caller.viewer)
    response = render(
        request,
        "clone_long.html",
        {
            "gallery": clone_long.cards(first.jobs),
            "next_offset": first.next_offset,
            "hidden_count": gallery.hidden_count(caller.viewer),
            "api_keys": caller.api_keys,
            **dict(
                clone_long.form_view(caller.actor, caller.assets_root, video or []),
            ),
        },
    )
    response.headers.update(NO_STORE)
    return response


@router.get("/gallery")
def gallery_page(request: Request, viewer: Viewing, query: GalleryParams) -> Response:
    found = gallery.page(viewer, query)
    return render(
        request,
        "clone_long_gallery_fragment.html",
        {"gallery": clone_long.cards(found.jobs), "next_offset": found.next_offset},
    )


@router.get("/cards/{job_id}")
def one_card(request: Request, job_id: JobId, viewer: Viewing) -> Response:
    response = render(
        request,
        "_clone_long_card.html",
        {"job": clone_long.card_of(job_id, viewer.actors)},
    )
    response.headers.update(NO_STORE)
    return response


@router.post("/run", status_code=202, dependencies=[Idempotent])
def run(form: LongCloneFormFields, service: LongClones) -> LongCloneQueued:
    return LongCloneQueued(job_id=service.start(form))


@router.post("/jobs/{job_id}/pieces", status_code=202, dependencies=[Idempotent])
def next_piece(
    job_id: JobId,
    form: Annotated[PieceForm, Form()],
    service: LongClones,
) -> LongCloneQueued:
    return LongCloneQueued(
        job_id=service.proceed(job_id, form.index, form.regenerate, form.api_key),
    )


add_job_routes(
    router,
    JobPage(
        title=clone_long_constants().label,
        back_url=clone_long_constants().prefix,
        back_label="clone another",
        show_inputs=True,
    ),
    FixedText(clone_long_constants().generating_next),
)
