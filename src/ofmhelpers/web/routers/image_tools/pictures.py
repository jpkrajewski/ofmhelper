# Copyright (C) 2026 jpkrajewski

from typing import Annotated

from fastapi import APIRouter, Depends, Form, Query, Request
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel

from ofmhelpers.db.jobs.schema import Job
from ofmhelpers.db.picture_presets.schema import PicturePreset
from ofmhelpers.features.forms import PaidForm
from ofmhelpers.features.jobs.models import TaskCard
from ofmhelpers.features.jobs.schema import JobsQueued
from ofmhelpers.features.pictures import service
from ofmhelpers.features.pictures.models import (
    PictureRunForm,
    PictureSubmission,
    PresetEditSubmission,
    PresetSubmission,
)
from ofmhelpers.features.pictures.service import (
    LABEL,
    TASK,
    run_picture,
)
from ofmhelpers.features.pictures.targets import (
    PICTURE_TARGETS,
    PRESET_ASPECTS,
    PictureTarget,
    aspect_of,
    nearest_aspect,
    run_aspect,
)
from ofmhelpers.features.pictures.targets import resolution as _resolution
from ofmhelpers.web.access import Area
from ofmhelpers.web.dependencies import (
    Access,
    Actor,
    AssetsRoot,
    Caller,
    OwnerId,
    PaidFormReader,
    Viewing,
)
from ofmhelpers.web.gallery import Gallery, GalleryPageSize, GalleryParams
from ofmhelpers.web.routers.image_tools.constants import image_tools_constants
from ofmhelpers.web.routers.task_helpers import FixedText, JobPage, add_job_routes
from ofmhelpers.web.templates_config import render, render_polled
lazy from ofmhelpers.web.routers.registry import task_card

__all__ = [
    "LABEL",
    "PICTURE_TARGETS",
    "PRESET_ASPECTS",
    "TASK",
    "PictureTarget",
    "_resolution",
    "aspect_of",
    "describe",
    "nearest_aspect",
    "router",
    "run_aspect",
    "run_picture",
]

router: APIRouter = APIRouter(
    prefix="/pictures",
    tags=["pictures"],
    dependencies=[Access(Area.PICTURES)],
)

gallery = Gallery({TASK}, GalleryPageSize())


class PresetDeleted(BaseModel):
    deleted: int


def _cards(jobs: list[Job]) -> list[TaskCard]:
    task_cards: list[TaskCard] = []
    for job in jobs:
        task_cards.append(task_card(job))
    return task_cards


@router.get("")
def page(
    request: Request,
    owner_id: OwnerId,
    caller: Caller,
    preset: Annotated[int | None, Query()] = None,
) -> Response:
    first = gallery.page(caller.viewer)
    return render(
        request,
        "pictures.html",
        {
            "api_keys": caller.api_keys,
            "gallery": _cards(first.jobs),
            "next_offset": first.next_offset,
            "hidden_count": gallery.hidden_count(caller.viewer),
            **dict(service.form_view(owner_id, caller.actor, preset)),
        },
    )


@router.get("/gallery")
def gallery_page(request: Request, viewer: Viewing, query: GalleryParams) -> Response:
    found = gallery.page(viewer, query)
    return render(
        request,
        "generate_gallery_fragment.html",
        {"gallery": _cards(found.jobs), "next_offset": found.next_offset},
    )


@router.get("/gallery/latest")
def gallery_latest(request: Request, viewer: Viewing) -> Response:
    return render_polled(
        request,
        "generate_gallery_fragment.html",
        {"gallery": _cards(gallery.page(viewer).jobs), "next_offset": None},
    )


@router.get("/presets/{preset_id}/images/{index}")
def preset_image(preset_id: int, index: int, owner_id: OwnerId) -> FileResponse:
    return FileResponse(
        service.image_thumb(preset_id, index, owner_id),
        media_type="image/webp",
        headers=image_tools_constants().image_cache,
    )


@router.post("/presets", status_code=201)
def create_preset(
    form: Annotated[PresetSubmission, Form()],
    owner_id: OwnerId,
    assets_root: AssetsRoot,
) -> PicturePreset:
    return service.create_preset(form, owner_id, assets_root)


@router.post("/presets/{preset_id}")
def update_preset(
    preset_id: int,
    form: Annotated[PresetEditSubmission, Form()],
    owner_id: OwnerId,
    assets_root: AssetsRoot,
) -> PicturePreset:
    return service.update_preset(preset_id, form, form.keep, owner_id, assets_root)


@router.post("/presets/{preset_id}/delete")
def delete_preset(preset_id: int, owner_id: OwnerId) -> PresetDeleted:
    return PresetDeleted(deleted=service.delete_preset(preset_id, owner_id))


PicturePaidFormFields = Annotated[
    PaidForm,
    Depends(PaidFormReader(offered=tuple(PICTURE_TARGETS))),
]


def _picture_run_form(
    paid_form: PicturePaidFormFields,
    submitted: Annotated[PictureSubmission, Form()],
) -> PictureRunForm:
    return PictureRunForm(paid_form=paid_form, submitted=submitted)


PictureRunFormFields = Annotated[PictureRunForm, Depends(_picture_run_form)]


@router.post("/run", status_code=202)
def run(
    form: PictureRunFormFields,
    actor: Actor,
    owner_id: OwnerId,
    assets_root: AssetsRoot,
) -> JobsQueued:
    return service.start(form, run_picture, actor, owner_id, assets_root)


def describe(job: Job) -> str:
    return service.describe_preset(job.params)


add_job_routes(
    router,
    JobPage(
        title=LABEL,
        back_url="/pictures",
        back_label="make more",
        show_inputs=True,
    ),
    FixedText("Generating picture…"),
)
