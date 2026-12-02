# Copyright (C) 2026 jpkrajewski

import re

from ofmhelpers.db.jobs.schema import Job
from ofmhelpers.features.assets.cards import AssetFile
from ofmhelpers.web.routers.task_helpers import (
    asset_card,
    download_name,
    serve_job_file,
)


def test_images_and_videos_get_camera_roll_names():
    assert re.fullmatch(r"IMG_\d{4}\.png", download_name("seedream_ab12cd.png"))
    assert re.fullmatch(r"VID_\d{4}\.mp4", download_name("wan3_9f8e_capcut.mp4"))


def test_other_files_keep_their_name():
    assert download_name("copies.zip") == "copies.zip"
    assert download_name("voice.mp3") == "voice.mp3"


def test_prefixes_come_from_config(monkeypatch):
    monkeypatch.setenv("OFM_IMAGE_DOWNLOAD_PREFIX", "PIC")
    assert re.fullmatch(r"PIC\d{4}\.jpg", download_name("x.jpg"))


def test_asset_card_carries_the_download_name():
    card = asset_card(
        AssetFile(name="kie_result.jpg", index=0, files_prefix="/nanobanana/files/j1"),
    )
    assert card.name == "kie_result.jpg"
    assert re.fullmatch(r"IMG_\d{4}\.jpg", card.download_name)


def test_attachment_download_uses_the_camera_roll_name(tmp_path):
    out = tmp_path / "seedance_x1y2.mp4"
    out.write_bytes(b"mp4")
    job = Job(
        id="j1",
        task="seedance",
        created_at=0.0,
        status="done",
        result=[{"name": out.name, "path": str(out)}],
    )
    disposition = serve_job_file(job, 0).headers["content-disposition"]
    assert re.search(r'filename="VID_\d{4}\.mp4"', disposition)


def test_digit_count_comes_from_config(monkeypatch):
    monkeypatch.setenv("OFM_DOWNLOAD_NAME_DIGITS", "6")
    assert re.fullmatch(r"IMG_\d{6}\.png", download_name("x.png"))


def test_one_file_always_gets_the_same_name_and_files_differ():
    assert download_name("a.png") == download_name("a.png")
    names = {download_name(f"result_{i}.png") for i in range(50)}
    assert len(names) > 40


def test_one_name_in_two_jobs_saves_under_two_names():
    assert download_name("IMG_0001.png") == "IMG_3133.png"
    one = download_name("IMG_0001.png", "job-one")
    assert one == download_name("IMG_0001.png", "job-one")
    assert one != download_name("IMG_0001.png", "job-two")
    assert one != "IMG_3133.png"
