# Copyright (C) 2026 jpkrajewski

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
from pydantic import JsonValue, ValidationError

from ofmhelpers.integrations.short_links.providers.base import ProviderError, listed
from ofmhelpers.integrations.short_links.providers.bouncy_wire import (
    BouncyAnalytics,
    BouncyCreated,
    BouncyLimits,
    BouncyLink,
    BouncyLinks,
    BouncyUpdated,
    Bucket,
)
from ofmhelpers.integrations.short_links.providers.oopsie_wire import (
    OopsieAnswer,
    OopsiePage,
    OopsieSlugActivity,
    OopsieThemed,
    OopsieUsage,
)

ANSWERS = Path(__file__).parents[2] / "fixtures" / "providers"


def _answer(name: str) -> str:
    return (ANSWERS / name).read_text("utf-8")


def _oopsie_data(name: str) -> JsonValue:
    return OopsieAnswer.model_validate_json(_answer(name)).data


def _bouncy_row() -> dict:
    return json.loads(_answer("bouncy/links.json"))["data"][0]


def _oopsie_rows() -> list:
    return json.loads(_answer("oopsie/pages.json"))["data"]


def test_a_recorded_bouncy_listing_becomes_its_links():
    answer = BouncyLinks.model_validate_json(_answer("bouncy/links.json"))

    [row] = answer.data
    link = BouncyLink.model_validate(row)
    remote = link.remote()
    assert remote.remote_id == remote.slug == "sample-model"
    assert remote.domain == "bouncy.ai"
    assert remote.url == "https://bouncy.ai/sample-model"
    assert remote.destination == "https://www.stacked.com/@sample_model/membership"
    assert remote.active is True
    assert remote.adult is None
    assert remote.created_at == 1795541632.0
    assert link.created_at.nanoseconds == 353000000
    assert answer.pagination.has_more is False


def test_a_recorded_bouncy_create_answer_is_its_link():
    made = BouncyCreated.model_validate_json(_answer("bouncy/created.json")).data
    remote = made.remote(adult=True)

    assert (remote.remote_id, remote.url) == (
        "sample-link",
        "https://bouncy.ai/sample-link",
    )
    assert (
        remote.created_at
        == datetime(
            2026,
            11,
            29,
            7,
            57,
            23,
            188000,
            tzinfo=UTC,
        ).timestamp()
    )


def test_a_recorded_bouncy_update_lists_the_target_and_the_gate():
    updated = BouncyUpdated.model_validate_json(_answer("bouncy/updated.json"))

    assert {"destination", "forceAdultWarning"} <= set(updated.updated_fields)


def test_a_bouncy_link_made_says_its_gate():
    link = BouncyLink.model_validate(_bouncy_row())

    assert link.remote(adult=True).adult is True


def test_recorded_bouncy_limits_are_the_usage():
    usage = BouncyLimits.model_validate_json(_answer("bouncy/limits.json"))

    found = usage.data.links.usage()
    assert (found.used, found.limit, found.active, found.active_limit) == (
        2,
        10,
        2,
        5,
    )


def test_a_bouncy_limit_of_minus_one_is_unlimited():
    body = json.loads(_answer("bouncy/limits.json"))
    body["data"]["links"]["totalLimit"] = -1
    body["data"]["links"]["activeLimit"] = -1

    found = BouncyLimits.model_validate(body).data.links.usage()
    assert (found.limit, found.active_limit) == (None, None)


def test_recorded_bouncy_analytics_are_its_buckets():
    answer = BouncyAnalytics.model_validate_json(_answer("bouncy/analytics.json"))

    [bucket] = answer.daily_views
    assert (bucket.date, bucket.views, bucket.clicks) == ("2026-11-26", 1, 0)
    assert bucket.hour() == datetime(2026, 11, 26, tzinfo=UTC)


def test_an_hourly_bouncy_bucket_is_its_hour():
    bucket = Bucket(date="2026-11-26 13", views=1, clicks=1)

    assert bucket.hour() == datetime(2026, 11, 26, 13, tzinfo=UTC)


def test_a_bouncy_bucket_without_counts_counts_zero():
    bucket = Bucket.model_validate({"date": "2026-11-26"})

    assert (bucket.views, bucket.clicks) == (0, 0)


@pytest.mark.parametrize(
    "answered",
    [
        "https://www.fanvue.com/sample_model/moved/",
        " https://www.fanvue.com/sample_model/moved ",
    ],
)
def test_an_oopsie_page_points_to_its_target_after_the_provider_tidies_it(answered):
    page = OopsiePage.model_validate(_oopsie_rows()[0])
    page.theme.destination_url = answered

    assert page.theme.points_to("https://www.fanvue.com/sample_model/moved")
    assert not page.theme.points_to("https://www.fanvue.com/sample_model/other")


@pytest.mark.parametrize("label", ["yesterday", "2026-11", "2026-11-26 noon", ""])
def test_a_bouncy_bucket_with_an_unreadable_date_is_refused(label):
    with pytest.raises(ValidationError):
        Bucket(date=label, views=1, clicks=1)


def test_a_bouncy_404_shows_its_error_and_message():
    problem = ProviderError.model_validate_json(_answer("bouncy/not_found.json"))

    assert problem.text() == 'Not Found: Deeplink not found for "does-not-exist".'
    assert problem.error_code is None


def test_a_bouncy_quota_refusal_carries_its_code():
    problem = ProviderError.model_validate(
        {"error": {"message": "Upgrade", "code": "plan_upgrade_required"}},
    )

    assert (problem.text(), problem.error_code) == ("Upgrade", "plan_upgrade_required")


@pytest.mark.parametrize(
    "broken",
    [
        {"isActive": "maybe"},
        {"createdAt": "2026-11-16"},
        {"url": None},
    ],
)
def test_a_bouncy_link_with_a_wrong_field_is_refused(broken):
    row = _bouncy_row()
    row.update(broken)

    with pytest.raises(ValidationError):
        BouncyLink.model_validate(row)


def test_a_bouncy_link_without_its_destination_is_refused():
    row = _bouncy_row()
    del row["destination"]

    with pytest.raises(ValidationError):
        BouncyLink.model_validate(row)


def test_a_bouncy_listing_without_has_more_is_refused():
    body = json.loads(_answer("bouncy/links.json"))
    del body["pagination"]["hasMore"]

    with pytest.raises(ValidationError):
        BouncyLinks.model_validate(body)


def test_one_bad_bouncy_row_is_dropped_and_the_good_one_kept(caplog):
    good = _bouncy_row()
    bad = _bouncy_row()
    bad["isActive"] = "maybe"

    found = listed("bouncy", [bad, good], BouncyLink.listed_remote)

    [kept] = found.links
    assert kept.slug == "sample-model"
    assert found.complete is False
    assert "a listed link was dropped" in caplog.text


def test_recorded_oopsie_pages_become_gated_direct_links():
    first = OopsiePage.model_validate(_oopsie_rows()[0]).remote()
    assert first.remote_id == first.slug == "sample.model.1"
    assert first.url == "https://oopsie.bio/sample.model.1"
    assert first.destination == "https://www.fanvue.com/sample_model/fv-1"
    assert (first.active, first.adult) == (True, True)
    assert first.created_at == pytest.approx(1794855468.70316)


def test_an_oopsie_patch_keeps_the_theme_keys_it_does_not_know():
    page = OopsiePage.model_validate(_oopsie_rows()[0])
    page.theme.destination_url = "https://www.fanvue.com/sample_model/moved"

    sent = OopsieThemed(theme=page.theme).model_dump(mode="json")

    assert sent["theme"]["country_destinations"] == {"blocked": [], "alternatives": []}
    assert sent["theme"]["destination_url_restricted"] == ""
    assert sent["theme"]["deeplink_escape"] is True
    assert sent["theme"]["destination_url"] == (
        "https://www.fanvue.com/sample_model/moved"
    )


def test_recorded_oopsie_usage_is_the_usage():
    usage = OopsieUsage.model_validate(_oopsie_data("oopsie/usage.json")).usage()

    assert (usage.used, usage.limit) == (29, 50)


def test_an_oopsie_404_is_a_failed_answer_with_its_error():
    answer = OopsieAnswer.model_validate_json(_answer("oopsie/not_found.json"))
    problem = ProviderError.model_validate_json(_answer("oopsie/not_found.json"))

    assert answer.success is False
    assert problem.text() == "Page not found"


@pytest.mark.parametrize(
    "broken",
    [
        {"is_active": "maybe"},
        {"created_at": "yesterday"},
        {"created_at": "2026-11-16T18:57:48"},
        {"theme": {"page_type": "direct", "age_gate": True}},
        {
            "theme": {
                "page_type": "direct",
                "age_gate": True,
                "preferred_public_host": "oopsie.bio",
            },
        },
        {
            "theme": {
                "page_type": "links",
                "age_gate": True,
                "preferred_public_host": "oopsie.bio",
            },
            "links": [{"url": "https://onlyfans.com/x", "enabled": False}],
        },
    ],
)
def test_an_oopsie_page_with_a_wrong_field_is_refused(broken):
    page = _oopsie_rows()[0]
    page.update(broken)

    with pytest.raises(ValidationError):
        OopsiePage.model_validate(page)


def test_a_link_page_sends_to_its_first_enabled_link():
    page = _oopsie_rows()[0]
    page["theme"] = {
        "page_type": "links",
        "age_gate": True,
        "preferred_public_host": "oopsie.bio",
    }
    page["links"] = [
        {"url": "https://onlyfans.com/off", "enabled": False},
        {"url": "https://onlyfans.com/on"},
    ]

    assert OopsiePage.model_validate(page).destination() == "https://onlyfans.com/on"


def test_one_bad_oopsie_row_is_dropped_and_the_good_ones_kept(caplog):
    [first, second] = _oopsie_rows()
    first["is_active"] = "maybe"

    found = listed("oopsie", [first, second], OopsiePage.listed_remote)

    [kept] = found.links
    assert kept.slug == "othermodel"
    assert found.complete is False
    assert "a listed link was dropped" in caplog.text


def test_an_oopsie_series_without_a_number_per_label_is_refused():
    with pytest.raises(ValidationError):
        OopsieSlugActivity.model_validate(
            {
                "labels": ["11-25", "11-26"],
                "series": [{"slug": "a", "views": [1], "clicks": [1, 2]}],
            },
        )
