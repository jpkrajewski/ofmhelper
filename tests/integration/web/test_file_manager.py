# Copyright (C) 2026 jpkrajewski

import io
import os
import shutil
import subprocess
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from signin import sign_in, sign_in_agency

from ofmhelpers.db.jobs.store import create_job, fail_job
from ofmhelpers.db.users import store as users
from ofmhelpers.db.users.schema import UserForm
from ofmhelpers.features.assets import store as task_helper_uploads
from ofmhelpers.features.files.disk import within_roots
from ofmhelpers.features.jobs.runner import run_job
from ofmhelpers.web.main import app


@pytest.fixture
def client():
    c = TestClient(app)
    sign_in_agency(c)
    yield c
    c.close()


@pytest.fixture(autouse=True)
def root(monkeypatch, tmp_path):
    found = tmp_path / "kieai_out"
    found.mkdir()
    monkeypatch.setenv("OFM_AIGEN_OUT_DIR", str(found))
    monkeypatch.setenv("OFM_UPLOADS_ROOT", str(tmp_path / "uploads"))
    return found


def _page(client) -> str:
    r = client.get("/file-manager/disk", params={"root": "kieai_out"})
    assert r.status_code == 200
    return r.text


def test_files_are_listed_newest_first(client, root):
    old, new = root / "old.png", root / "new.png"
    Image.new("RGB", (8, 8)).save(old)
    Image.new("RGB", (8, 8)).save(new)
    os.utime(old, (time.time() - 3600, time.time() - 3600))

    page = _page(client)

    assert page.index("new.png") < page.index("old.png")
    assert "1 h ago" in page


def test_an_image_shows_a_thumbnail_and_opens_in_the_browser(client, root):
    Image.new("RGB", (900, 1600), "red").save(root / "result.png")

    page = _page(client)
    assert 'src="/file-manager/thumb?root=kieai_out&amp;path=result.png"' in page
    assert 'href="/file-manager/view?root=kieai_out&amp;path=result.png"' in page

    thumb = client.get(
        "/file-manager/thumb",
        params={"root": "kieai_out", "path": "result.png"},
    )
    assert thumb.status_code == 200
    assert thumb.headers["content-type"] == "image/webp"
    with Image.open(io.BytesIO(thumb.content)) as img:
        assert max(img.size) <= 480

    viewed = client.get(
        "/file-manager/view",
        params={"root": "kieai_out", "path": "result.png"},
    )
    assert viewed.status_code == 200
    assert viewed.headers["content-type"] == "image/png"
    assert "attachment" not in viewed.headers.get("content-disposition", "")


@pytest.mark.heavy
@pytest.mark.slow
def test_a_video_gets_its_first_frame_as_thumbnail(client, root):
    video = root / "clip.mp4"
    subprocess.run(
        [
            shutil.which("ffmpeg") or "ffmpeg",
            "-y",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc=size=320x568:rate=10:duration=1",
            "-pix_fmt",
            "yuv420p",
            str(video),
        ],
        check=True,
    )
    thumb = client.get(
        "/file-manager/thumb",
        params={"root": "kieai_out", "path": "clip.mp4"},
    )
    assert thumb.status_code == 200
    assert thumb.headers["content-type"] == "image/webp"


def test_a_broken_video_has_no_thumbnail_but_still_lists(client, root):
    (root / "broken.mp4").write_bytes(b"not a video")

    assert "broken.mp4" in _page(client)
    thumb = client.get(
        "/file-manager/thumb",
        params={"root": "kieai_out", "path": "broken.mp4"},
    )
    assert thumb.status_code == 404


def test_a_non_media_file_has_no_thumbnail_and_downloads_instead_of_running(
    client,
    root,
):
    (root / "page.html").write_text("<script>alert(1)</script>")

    page = _page(client)
    assert "/file-manager/thumb?root=kieai_out&amp;path=page.html" not in page
    thumb = client.get(
        "/file-manager/thumb",
        params={"root": "kieai_out", "path": "page.html"},
    )
    assert thumb.status_code == 404
    viewed = client.get(
        "/file-manager/view",
        params={"root": "kieai_out", "path": "page.html"},
    )
    assert viewed.headers["content-type"] == "application/octet-stream"
    assert "attachment" in viewed.headers["content-disposition"]


def test_view_and_thumb_never_leave_the_root(client, root):
    for route in ("view", "thumb"):
        r = client.get(
            f"/file-manager/{route}",
            params={"root": "kieai_out", "path": "../secret.png"},
        )
        assert r.status_code == 400


def test_a_non_admin_sees_no_file(root):
    Image.new("RGB", (8, 8)).save(root / "result.png")
    c = TestClient(app)
    sign_in(c)
    for route in ("view", "thumb"):
        r = c.get(
            f"/file-manager/{route}",
            params={"root": "kieai_out", "path": "result.png"},
            follow_redirects=False,
        )
        assert r.status_code == 403
    c.close()


@pytest.fixture
def assets(monkeypatch, tmp_path):
    found = tmp_path / "assets"
    monkeypatch.setattr(task_helper_uploads, "assets_root", lambda: found)
    return found


def _run(tmp_path, actor: int, task: str, name: str, *, status: str = "done") -> str:
    job_id = create_job(task, {"model": "wan-3"}, actor=str(actor))
    if status == "done":
        path = tmp_path / "kieai_out" / name
        Image.new("RGB", (64, 64), "blue").save(path)
        run_job(job_id, lambda: [{"name": name, "path": str(path)}], {})
    elif status == "failed":
        fail_job(job_id, "No credits")
    return job_id


def _section(client, user_id: int, section: str) -> str:
    r = client.get("/file-manager", params={"user": user_id, "section": section})
    assert r.status_code == 200
    return r.text


def test_users_are_listed_with_their_files_per_section(client, tmp_path, assets):
    ann = users.add_user(UserForm(email="ann@example.com"))
    _run(tmp_path, ann.id, "ai", "a.png")
    _run(tmp_path, ann.id, "clone", "c1.png")
    _run(tmp_path, ann.id, "clone", "c2.png")
    _run(tmp_path, ann.id, "clone", "x", status="failed")
    _run(tmp_path, ann.id, "download_media", "d.png")
    _run(tmp_path, ann.id, "uniqify", "u.png")

    page = client.get("/file-manager").text

    assert "ann@example.com" in page
    expected = {"aigen": 1, "clone": 2, "downloads": 1, "uploads": 0, "other": 1}
    for key, n in expected.items():
        assert f'href="/file-manager?user={ann.id}&section={key}">{n}</a>' in page


def test_a_section_shows_only_files_on_disk_newest_first(client, tmp_path, assets):
    ann = users.add_user(UserForm(email="ann@example.com"))
    bob = users.add_user(UserForm(email="bob@example.com"))
    first = _run(tmp_path, ann.id, "clone", "first.png")
    second = _run(tmp_path, ann.id, "clone", "second.png")
    _run(tmp_path, ann.id, "clone", "x", status="failed")
    _run(tmp_path, ann.id, "clone", "x", status="running")
    _run(tmp_path, ann.id, "ai", "not-a-clone.png")
    _run(tmp_path, bob.id, "clone", "bobs.png")

    page = _section(client, ann.id, "clone")

    assert page.count('class="fm-tile"') == 2
    assert page.index("second.png") < page.index("first.png")
    assert "No credits" not in page
    assert "not-a-clone.png" not in page
    assert "bobs.png" not in page
    assert f'src="/file-manager/runs/{second}/0/thumb"' in page
    assert (
        client.get(f"/file-manager/runs/{first}/0/thumb").headers["content-type"]
        == "image/webp"
    )
    assert (
        client.get(f"/file-manager/runs/{first}/0").headers["content-type"]
        == "image/png"
    )
    downloaded = client.get(f"/file-manager/runs/{first}/0", params={"download": 1})
    assert "attachment" in downloaded.headers["content-disposition"]


def test_a_long_clone_is_filed_under_clone(client, tmp_path, assets):
    ann = users.add_user(UserForm(email="ann@example.com"))
    _run(tmp_path, ann.id, "clone", "short.png")
    _run(tmp_path, ann.id, "clone_long", "long.png")

    page = client.get("/file-manager").text

    assert f'href="/file-manager?user={ann.id}&section=clone">2</a>' in page
    assert f'href="/file-manager?user={ann.id}&section=other">0</a>' in page
    assert "long.png" in _section(client, ann.id, "clone")


def test_a_done_run_whose_file_is_gone_shows_nothing(client, tmp_path, assets):
    ann = users.add_user(UserForm(email="ann@example.com"))
    _run(tmp_path, ann.id, "download_videos", "v.png")
    (tmp_path / "kieai_out" / "v.png").unlink()
    assert "fm-tile" not in _section(client, ann.id, "downloads")


def test_deleting_a_runs_file_goes_back_to_its_section(client, tmp_path, assets):
    ann = users.add_user(UserForm(email="ann@example.com"))
    job = _run(tmp_path, ann.id, "clone", "gone.png")

    r = client.post(f"/file-manager/runs/{job}/0/delete", follow_redirects=False)

    assert r.status_code == 303
    assert r.headers["location"] == f"/file-manager?user={ann.id}&section=clone"
    assert not (tmp_path / "kieai_out" / "gone.png").exists()
    assert "gone.png" not in _section(client, ann.id, "clone")


def test_upload_into_a_users_store_then_see_download_delete(client, assets):
    ann = users.add_user(UserForm(email="ann@example.com"))
    image = io.BytesIO()
    Image.new("RGB", (64, 64), "green").save(image, "PNG")

    r = client.post(
        f"/file-manager/assets/{ann.id}/upload",
        files=[("files", ("ref.png", image.getvalue(), "image/png"))],
        follow_redirects=False,
    )
    assert r.headers["location"] == f"/file-manager?user={ann.id}&section=uploads"

    page = _section(client, ann.id, "uploads")
    assert page.count('class="fm-tile"') == 1
    assert ">ref.png</a>" in page
    (stored,) = (assets / "users" / str(ann.id)).iterdir()
    q = {"path": str(stored)}
    assert client.get(f"/file-manager/assets/{ann.id}", params=q).status_code == 200
    thumb = client.get(f"/file-manager/assets/{ann.id}/thumb", params=q)
    assert thumb.headers["content-type"] == "image/webp"

    client.post(f"/file-manager/assets/{ann.id}/delete", params=q)
    assert not stored.exists()


def test_asset_upload_rejects_non_media(client, assets):
    ann = users.add_user(UserForm(email="ann@example.com"))

    r = client.post(
        f"/file-manager/assets/{ann.id}/upload",
        files=[("files", ("page.html", b"<script>", "text/html"))],
        follow_redirects=False,
    )

    assert r.status_code == 422
    assert not (assets / "users" / str(ann.id)).exists()


def test_a_users_store_never_serves_another_users_file(client, assets):
    ann = users.add_user(UserForm(email="ann@example.com"))
    bob = users.add_user(UserForm(email="bob@example.com"))
    bobs = assets / "users" / str(bob.id) / "x.png"
    bobs.parent.mkdir(parents=True)
    Image.new("RGB", (8, 8)).save(bobs)
    r = client.get(f"/file-manager/assets/{ann.id}", params={"path": str(bobs)})
    assert r.status_code == 404


def test_upload_into_a_disk_folder_never_overwrites(client, root):
    def upload():
        return client.post(
            "/file-manager/upload",
            data={"root": "kieai_out", "path": ""},
            files=[("files", ("a.txt", b"one", "text/plain"))],
            follow_redirects=False,
        )

    assert upload().status_code == 303
    assert (root / "a.txt").read_bytes() == b"one"
    assert upload().status_code == 409


def test_other_links_the_disk_browser(client, assets):
    ann = users.add_user(UserForm(email="ann@example.com"))
    assert 'href="/file-manager/disk"' in _section(client, ann.id, "other")


def test_a_user_sees_no_ones_files(tmp_path, assets):
    ann = users.add_user(UserForm(email="ann@example.com"))
    job = _run(tmp_path, ann.id, "clone", "x.png")
    c = TestClient(app)
    sign_in(c)
    assert c.get("/file-manager").status_code == 403
    assert c.get(f"/file-manager/runs/{job}/0").status_code == 403
    assert c.post(f"/file-manager/assets/{ann.id}/upload").status_code == 403
    c.close()


def test_a_run_result_outside_the_roots_is_not_served_or_deleted(
    client,
    tmp_path,
    assets,
):
    ann = users.add_user(UserForm(email="ann@example.com"))
    outside = tmp_path / "outside.png"
    Image.new("RGB", (8, 8)).save(outside)
    job = create_job("clone", {"model": "wan-3"}, actor=str(ann.id))
    run_job(job, lambda: [{"name": "outside.png", "path": str(outside)}], {})

    assert client.get(f"/file-manager/runs/{job}/0").status_code == 404
    assert client.post(f"/file-manager/runs/{job}/0/delete").status_code == 404
    assert outside.exists()
    assert "fm-tile" not in _section(client, ann.id, "clone")


def test_the_phones_backup_folder_is_never_listed_or_opened(client, tmp_path):
    kept = tmp_path / "uploads" / "backups" / "phones"
    kept.mkdir(parents=True)
    (kept / "dump.enc").write_bytes(b"secret")
    (tmp_path / "uploads" / "visible.txt").write_text("x")

    listing = client.get("/file-manager/disk", params={"root": "uploads"}).text

    assert "visible.txt" in listing
    assert "backups" not in listing
    for route in ("view", "download"):
        r = client.get(
            f"/file-manager/{route}",
            params={"root": "uploads", "path": "backups/phones/dump.enc"},
        )
        assert r.status_code == 400
    r = client.post(
        "/file-manager/delete",
        data={"root": "uploads", "path": "backups"},
        follow_redirects=False,
    )
    assert r.status_code == 400
    assert (kept / "dump.enc").exists()


def _symlink_loop(tmp_path):
    loop = tmp_path / "kieai_out" / "loop"
    try:
        loop.symlink_to(loop)
    except OSError:
        pytest.skip("symlinks need privileges here")
    return loop


def test_a_symlink_loop_does_not_break_the_listing(client, tmp_path):
    (tmp_path / "kieai_out" / "ok.txt").write_text("x")
    _symlink_loop(tmp_path)

    page = _page(client)

    assert "ok.txt" in page


def test_a_path_that_cannot_be_resolved_is_outside_the_roots(tmp_path, monkeypatch):
    def fail(self, *, strict=False):
        raise OSError

    monkeypatch.setattr(Path, "resolve", fail)

    assert within_roots(tmp_path / "kieai_out" / "loop") is False
