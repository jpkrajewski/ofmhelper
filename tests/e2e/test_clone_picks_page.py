# Copyright (C) 2026 jpkrajewski

import re
import subprocess
import time
lazy from pathlib import Path

import pytest
from e2e_session import Session
from playwright.sync_api import Request, expect

from ofmhelpers.db.jobs.store import get_job
from ofmhelpers.media.video_probe import duration_s, video_size

pytestmark = pytest.mark.e2e

CUT_TIMEOUT_MS = 60_000
DEFAULT_PROMPT = "Replace the subject in @Video1 with subject from @Image1"


@pytest.fixture
def long_video(tmp_path: Path) -> Path:
    path = tmp_path / "long.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc=size=320x240:rate=25",
            "-t",
            "16",
            "-pix_fmt",
            "yuv420p",
            str(path),
        ],
        check=True,
        timeout=60,
    )
    return path


def _picker(va: Session, field: str):
    return va.page.locator(f'.file-picker[data-field="{field}"]')


def test_fake_ai_runs_a_clone_with_the_typed_api_key(
    va: Session,
    subject_images: list[Path],
    source_videos: list[Path],
    tmp_path: Path,
):
    va.goto("/clone")
    va.page.select_option("#provider-select", "fake")
    expect(va.page.locator("#api-key-field")).to_be_visible()
    va.page.fill("#api-key", "fake-injection-1234")
    _picker(va, "image").locator(".file-add-input").set_input_files(
        str(subject_images[0]),
    )
    _picker(va, "videos").locator(".file-add-input").set_input_files(
        str(source_videos[0]),
    )
    expect(va.page.locator("#clone-cost")).to_be_visible()
    expect(va.page.locator("#clone-cost-note")).to_have_text(
        "Fake AI: $0.01 a second at 720P · testing only, nothing is billed",
    )

    with va.page.expect_response(lambda r: r.url.endswith("/clone/run")) as run:
        va.page.click('#clone-form button[type="submit"]')
        va.page.click("#clone-confirm-go")
    job_id = run.value.json()["job_ids"][0]

    card = va.page.locator("#clone-gallery .result-item").first
    video = card.locator("video.result-video")
    expect(video).to_be_visible(timeout=CUT_TIMEOUT_MS)
    response = va.page.request.get(video.get_attribute("src"))
    assert response.ok
    result = tmp_path / "fake-clone.mp4"
    result.write_bytes(response.body())
    source = video_size(source_videos[0], 10)
    assert duration_s(result, 10) == pytest.approx(
        duration_s(source_videos[0], 10),
        abs=0.6,
    )
    size = video_size(result, 10)
    assert (size.width, size.height) == (source.width, source.height)
    assert result.read_bytes() != source_videos[0].read_bytes()
    job = get_job(job_id)
    assert job.meta.generations[0].key_tail == "1234"
    assert job.cost_usd is None
    assert job.cost_estimated is False
    assert va.js_errors == []


def test_a_chip_adds_its_words_and_takes_them_back_out(va: Session):
    va.goto("/clone")
    prompt = va.page.locator("#clone-prompt")
    chip = va.page.locator(".clone-form .addon-chip", has_text="No tattoos")

    chip.click()
    expect(prompt).to_have_value(f"{DEFAULT_PROMPT}, no tattoos")
    expect(chip).to_have_attribute("aria-pressed", "true")
    chip.click()
    expect(prompt).to_have_value(DEFAULT_PROMPT)
    expect(chip).to_have_attribute("aria-pressed", "false")
    chip.click()
    prompt.press("End")
    prompt.press("Backspace")
    expect(prompt).to_have_value(DEFAULT_PROMPT)
    expect(chip).to_have_attribute("aria-pressed", "false")
    chip.click()
    prompt.press("End")
    prompt.press("Control+Backspace")
    expect(prompt).to_have_value(DEFAULT_PROMPT)
    assert va.js_errors == []


def test_start_asks_first_and_a_tile_then_picks_that_one_subject(
    va: Session,
    subject_images: list[Path],
    source_videos: list[Path],
):
    va.goto("/clone")
    va.page.select_option("#provider-select", "kie")
    va.page.fill("#api-key", "e2e-wrong-key")
    _picker(va, "image").locator(".file-add-input").set_input_files(
        [str(p) for p in subject_images],
    )
    _picker(va, "videos").locator(".file-add-input").set_input_files(
        [str(source_videos[0])],
    )
    runs: list[str] = []

    def record(request: Request) -> None:
        if request.url.endswith("/clone/run"):
            runs.append(request.url)

    va.page.on("request", record)

    va.page.click('#clone-form button[type="submit"]')
    dialog = va.page.locator("#clone-confirm")
    expect(dialog).to_be_visible()
    expect(dialog.locator("#clone-confirm-title")).to_have_text("Start 1 clone?")
    expect(dialog.locator(".clone-confirm-images img")).to_have_count(2)
    expect(dialog.locator(".clone-confirm-videos video")).to_have_count(1)
    expect(dialog.locator("#clone-confirm-prompt mark")).to_have_count(2)
    dialog.locator(".addon-chip", has_text="Remove text overlay").click()
    expect(dialog.locator("#clone-confirm-prompt")).to_contain_text(
        "remove text overlay",
    )
    expect(va.page.locator("#clone-prompt")).to_have_value(
        f"{DEFAULT_PROMPT}, remove text overlay",
    )
    dialog.locator('button[value="cancel"]').click()
    expect(dialog).to_be_hidden()
    assert runs == []

    with va.page.expect_response(lambda r: r.url.endswith("/clone/run")) as run:
        va.page.click('#clone-form button[type="submit"]')
        va.page.click("#clone-confirm-go")
    assert len(run.value.json()["job_ids"]) == 1
    assert run.value.request.post_data_buffer is not None
    assert b"remove text overlay" in run.value.request.post_data_buffer

    va.goto("/clone")
    tiles = va.page.locator(".subject-tile")
    expect(tiles).to_have_count(2)
    _picker(va, "image").locator(".file-add-input").set_input_files(
        [str(p) for p in subject_images],
    )
    tiles.first.click()
    expect(_picker(va, "image").locator(".file-order-list li")).to_have_count(1)
    expect(tiles.first).to_have_attribute("aria-pressed", "true")
    assert va.js_errors == []


def test_an_html_answer_to_start_shows_plain_words_and_leaves_no_stuck_card(
    va: Session,
    subject_images: list[Path],
    source_videos: list[Path],
):
    va.goto("/clone")
    va.page.select_option("#provider-select", "kie")
    va.page.fill("#api-key", "e2e-wrong-key")
    _picker(va, "image").locator(".file-add-input").set_input_files(
        [str(subject_images[0])],
    )
    _picker(va, "videos").locator(".file-add-input").set_input_files(
        [str(source_videos[0])],
    )
    va.page.route(
        "**/clone/run",
        lambda route: route.fulfill(
            status=200,
            content_type="text/html",
            body="<!doctype html><p>login</p>",
        ),
    )

    va.page.click('#clone-form button[type="submit"]')
    va.page.click("#clone-confirm-go")

    expect(va.page.locator("#clone-form .generation-status")).to_have_text(
        "Something went wrong. Try again.",
    )
    expect(va.page.get_by_text(re.compile("Uploading"))).to_have_count(0)
    expect(va.page.locator('#clone-form button[type="submit"]')).to_be_enabled()
    assert va.js_errors == []


def test_a_validation_answer_to_start_shows_its_plain_message(
    va: Session,
    subject_images: list[Path],
    source_videos: list[Path],
):
    va.goto("/clone")
    va.page.select_option("#provider-select", "kie")
    va.page.fill("#api-key", "e2e-wrong-key")
    _picker(va, "image").locator(".file-add-input").set_input_files(
        [str(subject_images[0])],
    )
    _picker(va, "videos").locator(".file-add-input").set_input_files(
        [str(source_videos[0])],
    )
    va.page.route(
        "**/clone/run",
        lambda route: route.fulfill(
            status=422,
            json={"detail": [{"msg": "Value error, File is empty"}]},
        ),
    )

    va.page.click('#clone-form button[type="submit"]')
    va.page.click("#clone-confirm-go")

    expect(va.page.locator("#clone-form .generation-status")).to_have_text(
        "File is empty",
    )
    assert va.js_errors == [
        (
            "Failed to load resource: the server responded with a status of 422 "
            "(Unprocessable Entity)"
        ),
    ]


def test_a_gallery_that_cannot_load_is_asked_again_slower_and_slower(va: Session):
    asked: list[float] = []

    def refuse(route) -> None:
        asked.append(time.monotonic())
        route.abort()

    va.goto("/clone")
    va.page.route("**/clone/gallery**", refuse)
    va.page.evaluate(
        """() => {
            const gallery = document.getElementById('clone-gallery');
            const sentinel = document.createElement('div');
            sentinel.className = 'gallery-sentinel';
            sentinel.dataset.nextOffset = '24';
            gallery.append(sentinel);
            gallery.dispatchEvent(new CustomEvent('gallery:replaced'));
        }""",
    )
    deadline = time.monotonic() + 10
    while len(asked) < 3 and time.monotonic() < deadline:
        va.page.wait_for_timeout(200)

    gaps: list[float] = []
    for index in range(1, len(asked)):
        gaps.append(asked[index] - asked[index - 1])
    assert len(asked) >= 3
    assert gaps[0] > 0.8
    assert gaps[1] > 1.5
    assert gaps[1] > gaps[0] * 1.5


def test_trim_it_cuts_the_long_video_and_clone_it_brings_the_form_back(
    va: Session,
    subject_images: list[Path],
    source_videos: list[Path],
    long_video: Path,
):
    va.goto("/clone")
    va.page.select_option("#provider-select", "kie")
    _picker(va, "image").locator(".file-add-input").set_input_files(
        [str(subject_images[0])],
    )
    va.page.locator(".clone-form .addon-chip", has_text="No tattoos").click()
    va.page.check('[name="mirror"]')
    _picker(va, "videos").locator(".file-add-input").set_input_files(
        [str(source_videos[0]), str(long_video)],
    )
    trim = va.page.locator("#clone-cost-lines .trim-btn")
    expect(trim).to_have_count(1)

    trim.click()
    va.page.wait_for_url(re.compile(r"/edit\?video="))
    expect(va.page.locator("#edit-length")).to_have_text("15.0 s")
    va.page.click("#edit-cut")
    clone_it = va.page.locator("#edit-clone")
    expect(clone_it).to_be_visible(timeout=CUT_TIMEOUT_MS)
    expect(va.page.locator("#edit-download")).to_be_visible()

    clone_it.click()
    va.page.wait_for_url(re.compile(r"/clone\?video=.*&from="))
    videos = _picker(va, "videos").locator(".file-order-list .item-name")
    expect(videos).to_have_count(2)
    expect(videos.nth(0)).to_contain_text("dance.mp4")
    expect(videos.nth(1)).to_contain_text("long_cut.mp4")
    expect(_picker(va, "image").locator(".file-order-list li")).to_have_count(1)
    expect(va.page.locator("#clone-prompt")).to_have_value(
        f"{DEFAULT_PROMPT}, no tattoos",
    )
    expect(va.page.locator('[name="mirror"]')).to_be_checked()
    expect(va.page.locator("#clone-cost-lines .trim-btn")).to_have_count(0)
    expect(va.page.locator("#clone-cost-summary")).to_have_text(
        "2 runs · 18.0 s of video",
    )
    assert va.js_errors == []
