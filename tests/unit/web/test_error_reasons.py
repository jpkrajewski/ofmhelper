# Copyright (C) 2026 jpkrajewski

import pytest

from ofmhelpers.features.clone_links.constants import clone_links_constants
from ofmhelpers.features.jobs.constants import jobs_constants
from ofmhelpers.features.jobs.models import JobStatusPayload
from ofmhelpers.features.jobs.schema import download_reason, error_reason


@pytest.mark.parametrize(
    ("error", "reason"),
    [
        (
            (
                "createTask rejected: {'code': 402, 'msg': 'Credits "
                "insufficient : Your current balance isn't enough'}"
            ),
            "No credits",
        ),
        (
            (
                "abc123 failed: The input or output was flagged as "
                "sensitive. Please try again with different inputs."
            ),
            "Flagged content",
        ),
        (
            (
                "kie.ai failed this generation: your content creation "
                "prompt contains NSFW, which isn't allowed"
            ),
            "Flagged content",
        ),
        (
            "Higgsfield failed this generation: rejected by content moderation",
            "Flagged content",
        ),
        (
            (
                "createTask rejected: {'code': 422, 'msg': 'reference_image_urls "
                "resolution is out of range', 'data': None}"
            ),
            "Input out of range",
        ),
        (
            (
                "createTask rejected: {'code': 422, 'msg': 'reference_video_urls "
                "duration must be between 1 and 15 seconds'}"
            ),
            "Input out of range",
        ),
        ("abc123 failed: Internal Error, Please try again later.", "Provider error"),
        (
            (
                "ERROR: [Instagram] DdolTu_JpJ0: Instagram "
                "sent an empty media response. "
                "Check if this post is accessible in your "
                "browser without being logged-in."
            ),
            "Post deleted or profile banned",
        ),
        (
            (
                "ERROR: [Instagram] DdolTu_JpJ0: The "
                "webpage request was redirected to the "
                "login page. You have exceeded the rate-limit for accessing posts "
                "anonymously. Use --cookies-from-browser "
                "or --cookies for the authentication."
            ),
            "Needs login",
        ),
        ("ERROR: [youtube] abc: Video unavailable", "Post deleted or profile banned"),
        (
            (
                "Higgsfield failed this generation: Your credit balance is too low to "
                "complete this request. Please top up your balance and try again."
            ),
            "No credits",
        ),
        (
            "500 Server Error: Internal Server Error for url: https://kieai.redpandaai.co/api/file-stream-upload",
            "Provider error",
        ),
        (
            (
                "HTTPSConnectionPool(host='api.kie.ai', "
                "port=443): Read timed out. (read timeout=30)"
            ),
            "Timed out",
        ),
        ("kie.ai failed this generation: generate task timeout.", "Timed out"),
        (
            (
                "createTask rejected: {'code': 500, 'msg': "
                "'File type not supported', 'data': None}"
            ),
            "Bad input file",
        ),
        (
            "cannot identify image file 'uploads/assets/x__IMG_2745.PNG'",
            "Bad input file",
        ),
        (
            (
                "Higgsfield failed this generation: The image dimensions "
                "or aspect ratio are not supported by this model."
            ),
            "Bad input file",
        ),
        ("createTask rejected: {'code': 401, 'msg': 'Unauthorized'}", "Wrong API key"),
        (
            "createTask rejected: {'code': 429, 'msg': 'Too many requests'}",
            "Rate limited",
        ),
        (
            "Higgsfield failed this generation: Generation failed",
            jobs_constants().fallback,
        ),
        (None, jobs_constants().fallback),
        ("", jobs_constants().fallback),
    ],
)
def test_error_maps_to_one_short_reason(error, reason):
    assert error_reason(error) == reason


@pytest.mark.parametrize(
    ("error", "reason"),
    [
        ("Could not download this reel", "Could not download"),
        (
            (
                "Could not download this reel: The webpage request was redirected"
                " to the login page. You have exceeded the rate-limit for"
                " accessing posts anonymously"
            ),
            "Could not download",
        ),
        (
            (
                "Could not download this reel: video: HTTP Error 401: Unauthorized"
                " | images: '401 Unauthorized' for 'https://www.instagram.com/p/X/'"
            ),
            "Could not download",
        ),
        (
            (
                "Needs login: upload your cookies on the Cookies page"
                " (Instagram: rate-limit reached or login required)"
            ),
            "Needs login",
        ),
        ("Too long for Wan 3.0: 15.1 s (the most is 15 s)", "Too long"),
        ("Stopped: the Generate was stopped", "Stopped"),
    ],
)
def test_a_run_that_never_reached_the_provider_says_so(error, reason):
    assert error_reason(error) == reason


@pytest.mark.parametrize(
    ("error", "reason"),
    [
        (clone_links_constants().could_not_download, "Could not download"),
        (clone_links_constants().no_video, "Could not download"),
        (clone_links_constants().not_kept, "Could not download"),
        (clone_links_constants().run_unreadable, "Could not download"),
        (clone_links_constants().needs_login, "Needs login"),
        (clone_links_constants().stopped, "Stopped"),
        (clone_links_constants().refetch, "Still generating"),
        (clone_links_constants().run_not_saved, "Still generating"),
    ],
)
def test_every_fixed_message_of_a_clone_links_run_has_its_label(error, reason):
    assert error_reason(error) == reason


@pytest.mark.parametrize(
    ("error", "reason"),
    [
        (
            "Higgsfield failed this generation: the video could not be made (401)",
            "Wrong API key",
        ),
        (
            "kie.ai failed this generation: generation stopped by moderation",
            "Flagged content",
        ),
        (
            "createTask rejected: {'code': 429, 'msg': 'too long a queue'}",
            "Rate limited",
        ),
    ],
)
def test_our_words_inside_a_providers_message_are_the_providers(error, reason):
    assert error_reason(error) == reason


def test_a_run_recovery_still_finishes_says_still_generating():
    error = (
        "kie.ai is still generating (task 8f2c-401-ab, waited 1800s). No action"
        " needed -- recovery finishes this job once kie.ai does."
    )

    assert error_reason(error) == "Still generating"


def test_status_payload_carries_the_reason_for_the_polling_cards():
    payload = JobStatusPayload(
        job_id="j",
        task="t",
        params={},
        status="failed",
        error="createTask rejected: {'code': 402}",
        result=[],
        failed_sources=[],
    )
    assert payload.model_dump()["error_reason"] == "No credits"


def test_status_json_has_exactly_the_keys_the_polling_cards_read():
    payload = JobStatusPayload(
        job_id="j",
        task="t",
        params={"a": 1},
        status="running",
        error=None,
        result=[],
        failed_sources=[],
    )

    assert set(payload.model_dump(mode="json")) == {
        "job_id",
        "task",
        "params",
        "status",
        "error",
        "result",
        "failed_sources",
        "preview",
        "stage",
        "error_reason",
        "error_line",
        "error_text",
    }


@pytest.mark.parametrize(
    ("error", "reason"),
    [
        (
            (
                "video: ERROR: [Instagram] DesPzbYsp: "
                "This content is only available for"
                " registered users who follow this account. Use --cookies-from-browser"
                " | images: [instagram][error] HttpError: '400 Bad Request'"
            ),
            "Private account: only its followers can see it",
        ),
        (
            (
                "images: [instagram][error] HttpError: '401 Unauthorized' for 'https://"
                "www.instagram.com/api/v1/media/1/info/' "
                "| video: ERROR: [Instagram] Dc1:"
                " There is no video in this post"
            ),
            "No video in this post (photos only)",
        ),
        (
            "ERROR: [Instagram] Dc1: No video formats found!; please report this issue",
            "Instagram gave no video (private, age-restricted or blocked)",
        ),
        (
            "video: ERROR: [Instagram] Dc1: Video unavailable",
            "Post deleted or profile banned",
        ),
        (
            "video: ERROR: Unsupported URL: https://xhamster19.com/gay/creators/x/shorts",
            "Not a link we can download",
        ),
        (
            (
                "video: x: The server may not support "
                "the current cipher list. | images:"
                " This post needs a login: upload your fresh cookies.txt at /cookies"
            ),
            "Instagram wants a login: upload fresh cookies on Cookies",
        ),
        (
            "video: ERROR: [youtube] abc: Sign in to confirm you're not a bot.",
            "YouTube wants a login (bot check): upload YouTube cookies on Cookies",
        ),
        (
            (
                "video: ERROR: [PornHub] 1: Unable to download webpage: HTTP Error 403:"
                " Forbidden"
            ),
            "The site refused us (403)",
        ),
        (
            (
                "ERROR: [Instagram] Dc1: Video info "
                "extraction failed: HTTP Error 400: Bad"
                " Request (caused by <HTTPError 400: Bad Request>)"
            ),
            "Instagram blocked the download for now: try again later",
        ),
        (
            (
                "video: ERROR: [Instagram] Dc1: Unable to download webpage: Failed to"
                " perform, curl: (7) CONNECT tunnel failed, response 502."
            ),
            "Connection failed (proxy or site down): try again",
        ),
        (
            (
                "video: ERROR: [Instagram] Dc1: Something "
                "nobody knew yet; please report"
                " this issue"
            ),
            "Something nobody knew yet",
        ),
    ],
)
def test_a_failed_link_says_the_real_reason(error, reason):
    assert download_reason(error) == reason
