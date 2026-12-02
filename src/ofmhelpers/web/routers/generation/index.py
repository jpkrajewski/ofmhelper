# Copyright (C) 2026 jpkrajewski

from fastapi import APIRouter, Request
from fastapi.responses import Response

from ofmhelpers.features.generate.page import form_view
from ofmhelpers.web.access import Area
from ofmhelpers.web.dependencies import Access, Actor, ApiKeys, Viewing
from ofmhelpers.web.gallery import Gallery, GalleryPageSize, GalleryParams
from ofmhelpers.web.responses import NO_STORE
from ofmhelpers.web.routers.registry import GENERATE_TOOLS, task_card
from ofmhelpers.web.templates_config import render, render_polled

router = APIRouter(
    prefix="/generate",
    tags=["generate"],
    dependencies=[Access(Area.GENERATE)],
)

gallery = Gallery(GENERATE_TOOLS, GalleryPageSize())


@router.get("")
def form(
    request: Request,
    actor: Actor,
    viewer: Viewing,
    api_keys: ApiKeys,
    query: GalleryParams,
) -> Response:
    first = gallery.page(viewer, query)
    task_cards = []
    for job in first.jobs:
        task_cards.append(task_card(job))
    response = render(
        request,
        "generate_form.html",
        {
            "api_keys": api_keys,
            "gallery": task_cards,
            "next_offset": first.next_offset,
            "hidden_count": gallery.hidden_count(viewer),
            "dates": query,
            **dict(form_view(actor)),
        },
    )
    response.headers.update(NO_STORE)
    return response


@router.get("/gallery")
def gallery_page(request: Request, viewer: Viewing, query: GalleryParams) -> Response:
    found = gallery.page(viewer, query)
    task_cards = []
    for job in found.jobs:
        task_cards.append(task_card(job))
    return render(
        request,
        "generate_gallery_fragment.html",
        {
            "gallery": task_cards,
            "next_offset": found.next_offset,
        },
    )


@router.get("/gallery/latest")
def gallery_latest(request: Request, viewer: Viewing, query: GalleryParams) -> Response:
    task_cards = []
    for job in gallery.page(viewer, query.newest()).jobs:
        task_cards.append(task_card(job))
    return render_polled(
        request,
        "generate_gallery_fragment.html",
        {
            "gallery": task_cards,
            "next_offset": None,
        },
    )
