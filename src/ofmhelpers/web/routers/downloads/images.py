# Copyright (C) 2026 jpkrajewski

from typing import Annotated

from fastapi import APIRouter, Form

from ofmhelpers.db.downloads.schema import DownloadsQueued
from ofmhelpers.features.downloads.images import run_downloads as _run_downloads
from ofmhelpers.web.access import Area
from ofmhelpers.web.dependencies import Access, Downloads
from ofmhelpers.web.routers.task_helpers import JobPage, ParamCount, add_job_routes

__all__ = ["_run_downloads", "router"]

router = APIRouter(
    prefix="/download-images",
    tags=["download-images"],
    dependencies=[Access(Area.DOWNLOAD_OLD)],
)


@router.post("/run", status_code=202)
def run(urls: Annotated[str, Form()], downloads: Downloads) -> DownloadsQueued:
    return downloads.images.start(urls)


add_job_routes(
    router,
    JobPage(
        title="Download images",
        back_url="/download-assets",
        back_label="download more",
    ),
    ParamCount("Downloading {} url(s)…", "urls"),
)
