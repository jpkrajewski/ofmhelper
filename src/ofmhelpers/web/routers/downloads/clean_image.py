# Copyright (C) 2026 jpkrajewski

from typing import Annotated

from fastapi import APIRouter, File

from ofmhelpers.features.assets.models import ImageUpload
from ofmhelpers.features.downloads import clean
from ofmhelpers.features.downloads.clean import run_clean as _run_clean
from ofmhelpers.features.jobs.schema import JobQueued
from ofmhelpers.web.access import Area
from ofmhelpers.web.dependencies import Access, Actor, AssetsRoot
from ofmhelpers.web.routers.task_helpers import JobPage, ParamCount, add_job_routes

__all__ = ["_run_clean", "router"]

router = APIRouter(
    prefix="/clean-images",
    tags=["clean-images"],
    dependencies=[Access(Area.DOWNLOAD_OLD)],
)


@router.post("/run", status_code=202)
def run(
    actor: Actor,
    assets_root: AssetsRoot,
    files: Annotated[
        list[ImageUpload],
        File(min_length=1, media_type="image/*"),
    ],
) -> JobQueued:
    return clean.start(files, actor, assets_root)


add_job_routes(
    router,
    JobPage(
        title="Clean images",
        back_url="/download-assets",
        back_label="clean more images",
    ),
    ParamCount("Cleaning {} image(s)…", "files"),
)
