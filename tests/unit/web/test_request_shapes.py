# Copyright (C) 2026 jpkrajewski

import inspect
from datetime import date
from typing import Annotated
from unittest.mock import MagicMock
lazy from collections.abc import Iterator

import pytest
from fastapi import FastAPI, Form, HTTPException
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from pydantic import BaseModel, Field, ValidationError

from ofmhelpers.config import settings
from ofmhelpers.features.forms import Files, FormModel, PaidForm, Stripped, Upper
from ofmhelpers.monitoring.telemetry import _request_attributes
from ofmhelpers.web.dependencies import PaidFormFields
from ofmhelpers.web.exceptions import REFUSALS, exception_handlers
from ofmhelpers.web.gallery import GalleryQuery
from ofmhelpers.web.routers import ROUTERS
from ofmhelpers.web.routers.inventory import phones


class _Form(FormModel):
    api_key: Stripped = ""
    provider: str = "the default provider"
    prompt: Stripped = "the default"
    resolution: Upper = "720P"
    name: str = Field("", max_length=5)
    links: list[str] = []
    image: Files


class _Required(FormModel):
    name: str


def _client() -> TestClient:
    app = FastAPI(exception_handlers=exception_handlers().model_dump())

    @app.post("/form")
    def form(sent: Annotated[_Form, Form()]):
        return {
            **sent.model_dump(exclude={"image"}),
            "image": [f.filename for f in sent.image],
        }

    @app.post("/required")
    def required(sent: Annotated[_Required, Form()]):
        return sent.name

    @app.post("/composed")
    def composed(paid_form: PaidFormFields, sent: Annotated[_Required, Form()]):
        return {"paid_form": paid_form.model_dump(), "name": sent.name}

    @app.post("/refuse/{index}")
    def refuse(index: int):
        error = list(REFUSALS)[index]
        raise error.__new__(error, "words for the person")

    return TestClient(app)


def test_a_blank_field_takes_its_default_like_a_form_parameter():
    body = _client().post("/form", data={"prompt": "", "provider": ""}).json()

    assert body["prompt"] == "the default"
    assert body["provider"] == "the default provider"


def test_one_flat_form_fills_the_paid_part_and_the_submission():
    body = (
        _client()
        .post("/composed", data={"api_key": " k ", "provider": "", "name": "n"})
        .json()
    )

    assert body == {
        "paid_form": {"api_key": "k", "provider": settings.aigen.default_provider},
        "name": "n",
    }


def test_a_paid_form_takes_its_provider_from_the_reader_only():
    with pytest.raises(ValidationError):
        PaidForm.model_validate({"api_key": "k"})


def test_a_file_sent_as_the_api_key_is_a_422_without_its_input():
    answer = _client().post(
        "/composed",
        data={"name": "n"},
        files={"api_key": ("key.txt", b"secret-key")},
    )

    assert answer.status_code == 422
    assert "secret-key" not in answer.text


def test_spaces_are_a_value_not_a_blank_field():
    body = _client().post("/form", data={"provider": "  "}).json()

    assert body["provider"] == "  "


def test_a_form_is_normalised_on_its_fields():
    body = (
        _client()
        .post("/form", data={"api_key": " k ", "prompt": " hi ", "resolution": "480p"})
        .json()
    )

    assert (body["api_key"], body["prompt"], body["resolution"]) == ("k", "hi", "480P")


def test_files_and_lists_arrive_inside_the_form():
    r = _client().post(
        "/form",
        data={"prompt": "hi", "links": ["a", "b"]},
        files=[("image", ("a.png", b"x")), ("image", ("b.png", b"y"))],
    )

    assert r.status_code == 200, r.text
    assert r.json()["links"] == ["a", "b"]
    assert r.json()["image"] == ["a.png", "b.png"]


def test_a_required_field_left_blank_is_missing():
    assert _client().post("/required", data={"name": ""}).status_code == 422


def test_a_field_over_its_limit_is_refused():
    assert _client().post("/form", data={"name": "toolong"}).status_code == 422


def test_a_refused_form_never_echoes_what_was_sent():
    r = _client().post("/required", data={"api_key": "sk-secret"})

    assert r.status_code == 422
    assert "sk-secret" not in r.text
    assert r.json()["detail"][0]["msg"] == "Field required"
    assert r.json()["detail"][0]["loc"] == ["body", "name"]


@pytest.mark.parametrize("index", range(len(REFUSALS)))
def test_a_refusal_answers_its_status_and_its_own_words(index):
    r = _client().post(f"/refuse/{index}")

    assert r.status_code == list(REFUSALS.values())[index]
    assert r.json() == {"detail": "words for the person"}


def test_only_the_phone_routes_that_use_a_secret_answer_the_vault_reason():
    with_reason = {
        route.endpoint.__name__
        for route in phones.router.routes
        if isinstance(route, APIRoute)
        and any(d.call is phones._vault_reason for d in route.dependant.dependencies)
    }

    assert with_reason == {
        "export",
        "secret",
        "revision_export",
        "revision_secret",
        "add",
        "edit",
        "add_login",
        "assign_account",
        "edit_login",
    }


def _logged(**values) -> dict:
    return _request_attributes(
        MagicMock(),
        {"values": values, "errors": []},
    ).model_dump()["values"]


def test_a_form_is_logged_field_by_field_and_its_key_stays_hidden():
    logged = _logged(form=PaidForm(api_key="sk-secret", provider="kie"))

    assert logged == {"api_key": "[hidden]", "provider": "kie"}


def test_a_gallerys_query_is_logged_field_by_field():
    logged = _logged(query=GalleryQuery(offset=20, hidden=True))

    assert logged == {
        "offset": 20,
        "hidden": True,
        "date_from": None,
        "date_to": None,
        "va": None,
        "not_uploaded": False,
    }


def test_a_gallerys_date_filter_is_logged():
    asked = GalleryQuery(date_from=date(2026, 11, 1), date_to=date(2026, 11, 12))

    assert _logged(query=asked) == {
        "offset": 0,
        "hidden": False,
        "date_from": date(2026, 11, 1),
        "date_to": date(2026, 11, 12),
        "va": None,
        "not_uploaded": False,
    }


def test_clones_own_filters_are_logged():
    asked = GalleryQuery(va=7, not_uploaded=True)

    assert _logged(query=asked) == {
        "offset": 0,
        "hidden": False,
        "date_from": None,
        "date_to": None,
        "va": 7,
        "not_uploaded": True,
    }


def test_every_route_says_what_it_returns():
    silent = [
        route.path
        for router in ROUTERS
        for route in router.routes
        if isinstance(route, APIRoute)
        and inspect.signature(route.endpoint).return_annotation
        is inspect.Signature.empty
    ]

    assert silent == []


def test_a_refusal_before_the_first_yield_would_answer_200():
    app = FastAPI()

    @app.post("/stream")
    def stream() -> Iterator[int]:
        raise HTTPException(status_code=400, detail="refused")
        yield 1

    r = TestClient(app, raise_server_exceptions=False).post("/stream")

    assert r.status_code == 200
    assert r.text == ""


def test_an_allowed_name_holding_a_whole_object_is_hidden():
    class _Preset(BaseModel):
        prompt: str = "her private prompt"

    assert _logged(preset=_Preset()) == {"preset": "[hidden]"}
    assert _logged(preset=7) == {"preset": 7}
    assert _logged(links=["a", "b"]) == {"links": ["a", "b"]}
