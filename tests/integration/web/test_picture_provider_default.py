# Copyright (C) 2026 jpkrajewski

import io

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image

from ofmhelpers.config import settings
from ofmhelpers.web.dependencies import PaidFormFields
from ofmhelpers.web.exceptions import exception_handlers
from ofmhelpers.web.routers.image_tools.pictures import PictureRunFormFields


def _client() -> TestClient:
    app = FastAPI(exception_handlers=exception_handlers().model_dump())

    @app.post("/pictures/run")
    def run(form: PictureRunFormFields) -> str:
        return form.paid_form.provider

    @app.post("/clone/run")
    def clone(paid_form: PaidFormFields) -> str:
        return paid_form.provider

    return TestClient(app)


def _picture() -> tuple[str, bytes, str]:
    buffer = io.BytesIO()
    Image.new("RGB", (8, 8), "teal").save(buffer, "PNG")
    return ("p.png", buffer.getvalue(), "image/png")


def _posted(form: dict[str, str]) -> str:
    form["preset"] = "1"
    form["api_key"] = "k"
    answer = _client().post(
        "/pictures/run",
        data=form,
        files=[("pictures", _picture())],
    )
    assert answer.status_code == 200, answer.text
    return answer.json()


@pytest.mark.parametrize("form", [{}, {"provider": ""}])
def test_pictures_without_a_provider_runs_on_the_default_picture_provider(
    monkeypatch,
    form,
):
    monkeypatch.setenv("OFM_DEFAULT_PROVIDER", "higgsfield")

    assert _posted(form) == "kie"


def test_pictures_without_a_provider_takes_the_app_default_when_it_makes_pictures(
    monkeypatch,
):
    monkeypatch.setenv("OFM_DEFAULT_PROVIDER", "runninghub")

    assert _posted({}) == "runninghub"


def test_pictures_keeps_a_provider_that_was_picked(monkeypatch):
    monkeypatch.setenv("OFM_DEFAULT_PROVIDER", "higgsfield")

    assert _posted({"provider": "apiyi"}) == "apiyi"


def test_other_paid_pages_keep_the_app_default(monkeypatch):
    monkeypatch.setenv("OFM_DEFAULT_PROVIDER", "higgsfield")

    answer = _client().post("/clone/run", data={"api_key": "k"})

    assert answer.json() == settings.aigen.default_provider == "higgsfield"
