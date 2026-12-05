# Copyright (C) 2026 jpkrajewski

from fastapi import APIRouter, Request
from fastapi.responses import Response

from ofmhelpers.db.jobs.schema import Job
from ofmhelpers.features.jobs.models import TaskCard
from ofmhelpers.web.access import Area
from ofmhelpers.web.dependencies import Access, Downloads, Viewing
from ofmhelpers.web.gallery import DownloadPageSize, Gallery, GalleryParams
from ofmhelpers.web.routers.registry import DOWNLOAD_TOOLS, task_card
from ofmhelpers.web.templates_config import render

router = APIRouter(
    prefix="/download-assets",
    tags=["download-assets"],
    dependencies=[Access(Area.DOWNLOAD)],
)

gallery = Gallery(
    set(DOWNLOAD_TOOLS),
    DownloadPageSize(),
    by_use=True,
)


def _cards(jobs: list[Job]) -> list[TaskCard]:
    cards: list[TaskCard] = []
    for job in jobs:
        cards.extend(task_card(job).per_file())
    return cards


@router.get("")
def form(
    request: Request,
    viewer: Viewing,
    query: GalleryParams,
    downloads: Downloads,
) -> Response:
    first = gallery.page(viewer, query)
    return render(
        request,
        "download_assets_form.html",
        {
            "gallery": _cards(first.jobs),
            "next_offset": first.next_offset,
            "hidden_count": gallery.hidden_count(viewer),
            "dates": query,
            "sheet_cooldown_s": downloads.sheet.cooldown_left(),
        },
    )


@router.get("/gallery")
def gallery_page(request: Request, viewer: Viewing, query: GalleryParams) -> Response:
    found = gallery.page(viewer, query)
    return render(
        request,
        "download_gallery_fragment.html",
        {"gallery": _cards(found.jobs), "next_offset": found.next_offset},
    )
