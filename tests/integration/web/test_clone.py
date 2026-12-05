# Copyright (C) 2026 jpkrajewski

import html as html_lib
import io
import json
import re
import subprocess
from pathlib import Path
from types import MappingProxyType

import pytest
import requests
from fastapi.testclient import TestClient
from idempotent import keyed
from PIL import Image
from signin import sign_in, sign_in_agency

import ofmhelpers.media.exports as exports_module
from ofmhelpers.db.documents.jobs import JobPreview
from ofmhelpers.db.jobs.schema import Job, ResultFile
from ofmhelpers.db.jobs.store import get_job, list_jobs
from ofmhelpers.features.assets import store as task_helper_uploads
from ofmhelpers.features.clone import export as clone_export
from ofmhelpers.features.clone import run as clone_run
from ofmhelpers.features.clone import service as clone_service
from ofmhelpers.integrations.ai_providers.apiyi.client import ApiyiClient
from ofmhelpers.integrations.ai_providers.apiyi.provider import ApiyiProvider
from ofmhelpers.integrations.ai_providers.base import TaskState
from ofmhelpers.integrations.ai_providers.errors import ProviderUnavailableError
from ofmhelpers.integrations.ai_providers.higgsfield.provider import HiggsfieldProvider
from ofmhelpers.integrations.ai_providers.kie.provider import KieProvider
from ofmhelpers.media.video_probe import duration_s
from ofmhelpers.web.main import app
from ofmhelpers.web.routers.generation import clone
from ofmhelpers.web.routers.task_helpers.responses import job_status_payload
from ofmhelpers.web.templates_config import render_partial

NEW = json.dumps([{"kind": "new"}])


def _new(n: int) -> str:
    return json.dumps([{"kind": "new"}] * n)


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(task_helper_uploads, "assets_root", lambda: tmp_path)
    c = TestClient(app)
    sign_in(c)
    return c


@pytest.fixture
def fake_runs(monkeypatch):
    monkeypatch.setattr(
        clone_service,
        "duration_s",
        lambda path, _t: "abcdefghijklmnopqrstuvwxyz".index(Path(path).name[-5]) + 2.6,
    )
    monkeypatch.setattr(clone_run, "generate_ai", lambda *_a, **_k: [])


def _png(value: int = 0) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (8, 8), (value, value, value)).save(out, "PNG")
    return out.getvalue()


def _post(client, videos, data=None, image: bytes | None = None):
    files = [
        ("image", ("face.png", _png() if image is None else image, "image/png")),
    ] + [("videos", (name, f"video-{name}".encode(), "video/mp4")) for name in videos]
    form = {
        "api_key": "k",
        "image_manifest": NEW,
        "videos_manifest": _new(len(videos)),
        **(data or {}),
    }
    return client.post("/clone/run", data=form, files=files, headers=keyed())


def test_run_rejects_invalid_image_content(client):
    before = len(list_jobs())

    r = _post(client, ["a.mp4"], image=b"not an image")

    assert r.status_code == 422
    assert len(list_jobs()) == before


@pytest.mark.parametrize(
    ("seconds", "expected"),
    [(0.4, 2), (7.4, 7), (7.6, 8), (45.0, 30)],
)
def test_duration_is_the_video_length_clamped_to_wan3(seconds, expected):
    for target in list(clone.CLONE_TARGETS.values()):
        assert clone.clip_duration(target.spec, seconds) == expected


def test_page_defaults(client):
    html = client.get("/clone").text
    assert clone.default_prompt() in html
    assert '<option value="720P" selected>' in html
    assert 'data-field="image" data-kind="image" data-max="10"' in html
    assert 'class="file-add-input" multiple' in html


def test_fake_ai_is_available_for_clone(client):
    html = client.get("/clone").text

    assert 'value="fake"' in html
    assert "Fake AI (testing)" in html


@pytest.mark.usefixtures("fake_runs")
def test_fake_clone_requires_an_api_key(client):
    r = _post(client, ["a.mp4"], {"provider": "fake", "api_key": ""})

    assert r.status_code == 400
    assert r.json()["detail"] == "API key is required"


@pytest.mark.usefixtures("fake_runs")
def test_run_queues_one_card_per_video_newest_first(client):
    r = _post(client, ["b.mp4", "a.mp4"])

    assert r.status_code == 202
    jobs = [get_job(j) for j in r.json()["job_ids"]]
    assert {j.task for j in jobs} == {"clone"}
    assert [j.params["duration"] for j in jobs] == [4, 3]
    assert {j.params["resolution"] for j in jobs} == {"720P"}
    assert all("clone_batch" not in j.params for j in jobs)
    html = r.json()["html"]
    assert html.count('class="result-item"') == 2
    cards = html.split('class="result-item"')[1:]
    assert ["a.mp4" in cards[0], "b.mp4" in cards[1]] == [True, True]
    page = client.get("/clone").text
    assert "b.mp4" in page
    assert "clone-batch" not in page


@pytest.mark.usefixtures("fake_runs")
def test_latest_gallery_shows_another_sessions_run(client, tmp_path):
    coworker = TestClient(app)
    sign_in(coworker)
    [theirs] = _post(coworker, ["a.mp4"]).json()["job_ids"]
    admin = TestClient(app)
    sign_in_agency(admin)
    [admins] = _post(admin, ["b.mp4"]).json()["job_ids"]

    html = client.get("/clone/gallery/latest").text
    assert f'data-job-id="{theirs}"' in html
    assert f'data-job-id="{admins}"' not in html
    assert "gallery-sentinel" not in html
    assert 'data-live-endpoint="/clone/gallery/latest"' in client.get("/clone").text


@pytest.mark.usefixtures("fake_runs")
def test_gallery_pages_like_every_other_gallery(client, monkeypatch):
    monkeypatch.setenv("OFM_GALLERY_LIMIT", "1")
    [old] = _post(client, ["a.mp4"]).json()["job_ids"]
    [new] = _post(client, ["b.mp4"]).json()["job_ids"]

    page = client.get("/clone").text
    assert f'data-job-id="{new}"' in page
    assert f'data-job-id="{old}"' not in page
    assert 'data-next-offset="1"' in page
    older = client.get("/clone/gallery?offset=1").text
    assert f'data-job-id="{old}"' in older
    assert "gallery-sentinel" not in older


@pytest.mark.usefixtures("fake_runs")
def test_recreate_resubmits_the_same_files_without_uploading(client):
    first = get_job(_post(client, ["a.mp4", "b.mp4"]).json()["job_ids"][0])
    image = first.params["reference_images"]
    video = first.params["reference_videos"]

    r = client.post(
        "/clone/run",
        headers=keyed(),
        data={
            "api_key": "k",
            "image_manifest": json.dumps([{"kind": "existing", "path": image[0]}]),
            "videos_manifest": json.dumps([{"kind": "existing", "path": video[0]}]),
        },
    )

    assert r.status_code == 202
    [job_id] = r.json()["job_ids"]
    params = get_job(job_id).params
    assert params["reference_images"] == image
    assert params["reference_videos"] == video


@pytest.mark.usefixtures("fake_runs")
@pytest.mark.parametrize(
    ("videos", "data", "detail"),
    [
        ([], {}, "Pick between 1 and"),
        (["a.mp4"], {"image_manifest": "[]"}, "Pick between 1 and 10 subject images"),
        (["a.mp4"], {"api_key": " "}, "API key is required"),
    ],
)
def test_run_rejects_a_bad_submit(client, videos, data, detail):
    r = _post(client, videos, data)
    assert r.status_code == 400
    assert detail in r.json()["detail"]


@pytest.mark.usefixtures("fake_runs")
def test_every_run_gets_all_the_subject_images(client):
    files = [
        ("image", (name, _png(index), "image/png"))
        for index, name in enumerate(("front.png", "side.png"))
    ] + [("videos", (n, n.encode(), "video/mp4")) for n in ("a.mp4", "b.mp4")]
    r = client.post(
        "/clone/run",
        headers=keyed(),
        data={"api_key": "k", "image_manifest": _new(2), "videos_manifest": _new(2)},
        files=files,
    )

    assert r.status_code == 202
    jobs = [get_job(j) for j in r.json()["job_ids"]]
    images = jobs[0].params["reference_images"]
    assert [Path(p).name.split("__", 1)[1] for p in images] == ["front.png", "side.png"]
    assert all(j.params["reference_images"] == images for j in jobs)
    assert json.dumps(images) in clone._card(jobs[0], []).params_json


@pytest.mark.usefixtures("fake_runs")
def test_run_caps_subject_images(client, monkeypatch):
    monkeypatch.setenv("OFM_CLONE_MAX_IMAGES", "1")
    files = [
        ("image", (name, _png(index), "image/png"))
        for index, name in enumerate(("x.png", "y.png"))
    ]
    files.append(("videos", ("a.mp4", b"a", "video/mp4")))
    r = client.post(
        "/clone/run",
        headers=keyed(),
        data={"api_key": "k", "image_manifest": _new(2), "videos_manifest": NEW},
        files=files,
    )
    assert r.status_code == 400


@pytest.mark.usefixtures("fake_runs")
def test_run_caps_videos_per_submit(client, monkeypatch):
    monkeypatch.setenv("OFM_CLONE_MAX_VIDEOS", "2")
    r = _post(client, ["a.mp4", "b.mp4", "c.mp4"])
    assert r.status_code == 400


@pytest.mark.usefixtures("fake_runs")
@pytest.mark.parametrize("provider", list(clone.CLONE_TARGETS))
def test_a_video_over_15_s_queues_nothing_on_any_provider(client, provider):
    before = len(list_jobs())

    r = _post(client, ["a.mp4", "p.mp4"], {"provider": provider})

    assert r.status_code == 400
    assert r.json()["detail"] == "p.mp4 is 17.6 s; Wan 3.0 takes at most 15 s"
    assert len(list_jobs()) == before


def test_one_unreadable_video_queues_nothing(client, monkeypatch):
    def probe(path, _timeout):
        if Path(path).name.endswith("bad.mp4"):
            raise ValueError
        return 5.0

    monkeypatch.setattr(clone_service, "duration_s", probe)
    before = len(list_jobs())
    r = _post(client, ["a.mp4", "bad.mp4"])
    assert r.status_code == 400
    assert "bad.mp4" in r.json()["detail"]
    assert len(list_jobs()) == before


def _job(job_id, status="running", **extra):
    return Job(
        id=job_id,
        task="clone",
        status=status,
        created_at=1.0,
        params={
            "prompt": "p",
            "resolution": "720P",
            "audio": True,
            "duration": 5,
            "export": "capcut",
            "reference_images": ["/a/img.png"],
            "reference_videos": [f"/a/{job_id}.mp4"],
        },
        **extra,
    )


def test_a_generated_clone_still_being_exported_says_what_for():
    hosted = JobPreview(remote_url="https://cdn/x.mp4", kind="video")
    waiting = job_status_payload(_job("s1"), "/clone/files")
    encoding = job_status_payload(_job("s2", preview=hosted), "/clone/files")
    done = job_status_payload(_job("s3", "done", preview=hosted), "/clone/files")
    plain = _job("s4", preview=hosted)
    plain.params["export"] = "original"
    saving = job_status_payload(plain, "/clone/files")

    assert waiting.stage is None
    assert encoding.stage == "Generated. Encoding: CapCut export…"
    assert done.stage is None
    assert saving.stage == "Generated. Saving…"


def test_a_running_card_is_the_shared_card_with_no_timer():
    html = render_partial("_clone_card.html", {"job": clone._card(_job("r1"), [])})
    assert "generating…" in html
    assert 'data-poll-prefix="/clone" data-poll-kind="video"' in html
    assert '<p class="source">CapCut export</p>' in html
    assert "data-started-at" not in html
    assert "data-took-s" not in html
    assert "result-actions" not in html


def _with_video(job: Job, tmp_path: Path) -> Path:
    video = tmp_path / ("0" * 64 + "__beach day.mp4")
    video.write_bytes(b"mp4")
    job.params["reference_videos"] = [str(video)]
    return video


@pytest.mark.parametrize(
    ("status", "error", "line"),
    [
        ("running", None, "generating…"),
        ("failed", "Generation failed", "Generation failed"),
    ],
)
def test_a_running_and_a_failed_card_show_the_video_being_cloned(
    status,
    error,
    line,
    tmp_path,
):
    job = _job("s1", status=status, error=error)
    video = _with_video(job, tmp_path)

    html = render_partial("_clone_card.html", {"job": clone._card(job, [])})

    asked = requests.utils.quote(str(video), safe="")
    picture = (
        f'<img class="result-video" data-clone-source'
        f' src="/refs/thumb?path={asked}&amp;size=400" alt="beach day.mp4"'
    )
    assert picture in html
    assert html.index("data-clone-source") < html.index(line)
    assert html.count("beach day.mp4") == 1 + html.count("__beach day.mp4")


def test_a_finished_card_shows_its_result_not_the_video_it_cloned(tmp_path):
    out = tmp_path / "result.mp4"
    out.write_bytes(b"mp4")
    job = _job(
        "s5",
        status="done",
        result=[ResultFile(name="result.mp4", path=str(out)).model_dump()],
    )
    _with_video(job, tmp_path)

    html = render_partial("_clone_card.html", {"job": clone._card(job, [])})

    assert "data-clone-source" not in html
    assert "<video" in html


def test_a_video_gone_from_the_store_asks_for_no_picture(tmp_path):
    swept = _job("s3")
    swept.params["reference_videos"] = [str(tmp_path / ("0" * 64 + "__gone.mp4"))]
    outside = _job("s4")
    (tmp_path / "plain.mp4").write_bytes(b"mp4")
    outside.params["reference_videos"] = [str(tmp_path / "plain.mp4")]
    none = _job("s2")
    none.params["reference_videos"] = []

    for job in (swept, outside, none):
        html = render_partial("_clone_card.html", {"job": clone._card(job, [])})
        assert "data-clone-source" not in html


def test_a_failed_card_offers_recreate_and_only_hide_in_its_menu():
    job = _job("f1", status="failed", error="Generation failed")
    html = render_partial("_clone_card.html", {"job": clone._card(job, [])})
    actions = html.split('class="result-actions"')[1]
    assert "recreate-btn" in actions
    assert "download-btn" not in actions
    menu = actions.split('class="menu-list"')[1]
    assert re.findall(r'class="menu-item ([\w-]+)"', menu) == ["hide-btn", "unhide-btn"]


def _clip(dest: Path, seconds: int) -> Path:
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            f"testsrc=size=64x64:duration={seconds}:rate=10",
            str(dest),
        ],
        check=True,
    )
    return dest


def test_duration_s_reads_the_container_length(tmp_path):
    assert duration_s(_clip(tmp_path / "c.mp4", 3), 20) == pytest.approx(3.0, abs=0.2)


def _stub(provider_cls, monkeypatch, sent):
    def submit(_self, spec, payload, idempotency_key):
        sent.append((spec.model_id, payload))
        return f"t{len(sent)}"

    def download(_self, url, dest):
        msg = "no download in tests"
        raise ProviderUnavailableError(msg)

    monkeypatch.setattr(
        provider_cls,
        "upload",
        lambda _self, p, max_bytes=None: f"https://up/{p.name}",
    )
    monkeypatch.setattr(provider_cls, "submit", submit)
    monkeypatch.setattr(
        provider_cls,
        "status",
        lambda _self, tid: TaskState(state="done", urls=[f"https://res/{tid}.mp4"]),
    )
    monkeypatch.setattr(provider_cls, "download", download)


def _post_clips(client, clips, data=None, key=None):
    return client.post(
        "/clone/run",
        headers=key or keyed(),
        data={
            "api_key": "k",
            "image_manifest": NEW,
            "videos_manifest": _new(len(clips)),
            **(data or {}),
        },
        files=[
            ("image", ("face.png", _png(), "image/png")),
            *[("videos", (c.name, c.read_bytes(), "video/mp4")) for c in clips],
        ],
    )


def test_a_double_click_pays_for_one_set_of_runs(client, tmp_path, monkeypatch):
    sent = []
    _stub(KieProvider, monkeypatch, sent)
    clips = [_clip(tmp_path / "a.mp4", 3)]
    key = keyed()

    first = _post_clips(client, clips, {"provider": "kie"}, key)
    again = _post_clips(client, clips, {"provider": "kie"}, key)

    assert (first.status_code, again.status_code) == (202, 200)
    assert again.json() == first.json()
    assert len(sent) == 1


def test_run_sends_kie_one_wan3_task_per_real_video(client, tmp_path, monkeypatch):
    sent = []
    _stub(KieProvider, monkeypatch, sent)
    clips = [_clip(tmp_path / "a.mp4", 3), _clip(tmp_path / "b.mp4", 5)]

    r = _post_clips(client, clips, {"provider": "kie"})

    assert r.status_code == 202, r.text
    assert [model for model, _ in sent] == ["wan/3-0-video", "wan/3-0-video"]
    for (_model, payload), name, seconds in zip(sent, "ab", [3, 5], strict=True):
        assert payload["prompt"] == clone.default_prompt()
        assert payload["duration"] == seconds
        assert payload["resolution"] == "720P"
        assert payload["nsfw_checker"] is False
        assert payload["reference_image_urls"][0].endswith("face.png")
        assert payload["reference_video_urls"][0].endswith(f"{name}.mp4")
    statuses = [get_job(j).status for j in r.json()["job_ids"]]
    assert statuses == ["done", "done"]


def test_run_on_apiyi_sends_dashscopes_body(client, tmp_path, monkeypatch):
    sent: list[dict] = []

    def submit(_self, path, **kwargs):
        sent.append(kwargs["json"])
        answer = requests.Response()
        answer.status_code = 200
        answer._content = json.dumps({"output": {"task_id": f"t{len(sent)}"}}).encode()
        return answer

    def download(_self, url, dest):
        msg = "no download in tests"
        raise ProviderUnavailableError(msg)

    monkeypatch.setattr(
        ApiyiProvider,
        "upload",
        lambda _self, p, max_bytes=None: f"https://up/{p.name}",
    )
    monkeypatch.setattr(ApiyiClient, "submit", submit)
    monkeypatch.setattr(
        ApiyiProvider,
        "status",
        lambda _self, tid: TaskState(state="done", urls=[f"https://res/{tid}.mp4"]),
    )
    monkeypatch.setattr(ApiyiProvider, "download", download)

    r = _post_clips(
        client,
        [_clip(tmp_path / "a.mp4", 3)],
        {"provider": "apiyi", "audio": "true"},
    )

    assert r.status_code == 202, r.text
    [body] = sent
    assert body["model"] == "wan3.0-video"
    parameters = body["parameters"]
    assert (parameters["resolution"], parameters["duration"]) == ("720P", 3)
    assert (parameters["ratio"], parameters["audio"]) == ("adaptive", True)
    image, video = body["input"]["media"]
    assert image["type"] == "reference_image"
    assert image["url"].endswith("face.png")
    assert video["type"] == "reference_video"
    assert video["url"].endswith("a.mp4")
    assert body["input"]["prompt"] == (
        clone.default_prompt()
        .replace("@Video1", "Video 1")
        .replace("@Image1", "Image 1")
    )
    assert get_job(r.json()["job_ids"][0]).status == "done"


def test_run_on_higgsfield_sends_its_own_field_names(client, tmp_path, monkeypatch):
    sent = []
    _stub(HiggsfieldProvider, monkeypatch, sent)

    r = _post_clips(
        client,
        [_clip(tmp_path / "a.mp4", 3)],
        {"provider": "higgsfield", "audio": "true"},
    )

    assert r.status_code == 202, r.text
    [(model, payload)] = sent
    assert model == "alibaba/wan-3.0/reference-to-video"
    assert payload["resolution"] == "720p", "Higgsfield spells it lower-case"
    assert payload["generate_audio"] is True
    assert payload["image_urls"][0].endswith("face.png")
    assert payload["video_urls"][0].endswith("a.mp4")
    job = get_job(r.json()["job_ids"][0])
    assert (job.params["provider"], job.params["resolution"]) == ("higgsfield", "720P")


@pytest.mark.usefixtures("fake_runs")
def test_run_rejects_a_provider_that_cannot_clone(client):
    assert _post(client, ["a.mp4"], {"provider": "not-a-provider"}).status_code == 400


@pytest.mark.usefixtures("fake_runs")
def test_run_checks_the_models_limits_before_queuing(client, monkeypatch):
    swapped = clone.CloneTarget(
        model="higgsfield:bytedance/seedance-2.0/reference-to-video",
        images="image_urls",
        video="video_urls",
        audio="generate_audio",
    )
    targets = MappingProxyType({**clone.CLONE_TARGETS, "higgsfield": swapped})
    monkeypatch.setattr(clone_service, "clone_targets", lambda: targets)
    files = [("image", (f"{i}.png", _png(i), "image/png")) for i in range(10)]
    files.append(("videos", ("a.mp4", b"a", "video/mp4")))
    before = len(list_jobs())

    r = client.post(
        "/clone/run",
        headers=keyed(),
        data={
            "api_key": "k",
            "provider": "higgsfield",
            "image_manifest": _new(10),
            "videos_manifest": NEW,
        },
        files=files,
    )

    assert r.status_code == 400
    assert "image_urls" in r.json()["detail"]
    assert len(list_jobs()) == before


def test_page_offers_the_providers_that_can_clone(client):
    html = client.get("/clone").text

    assert '<option value="kie"' in html
    assert '<option value="higgsfield"' in html
    assert '<option value="fake"' in html


def _run_clone(assets_root, **choice):
    return clone._run_clone(
        job_id="j",
        api_key="k",
        assets_root=assets_root,
        provider="kie",
        prompt="p",
        resolution="720P",
        duration=5,
        reference_images=["/x/face.png"],
        reference_videos=["/x/src.mp4"],
        **choice,
    )


def _generated(monkeypatch, result):
    monkeypatch.setattr(clone_run, "generate_ai", lambda *_a, **_k: result)


def test_export_is_one_dropdown_with_capcut_selected(client):
    html = client.get("/clone").text

    assert '<select id="clone-export" name="export"' in html
    assert '<option value="capcut" selected>CapCut export</option>' in html
    assert '<option value="original" >Original</option>' in html
    assert '<option value="iphone17" >iPhone 17 Pro Max</option>' in html
    assert '<input type="checkbox" name="mirror" value="true" >' in html
    assert 'name="capcut"' not in html


@pytest.mark.usefixtures("fake_runs")
def test_export_choice_is_stored_and_recreated(client):
    picked = get_job(
        _post(client, ["a.mp4"], {"export": "iphone17", "mirror": "true"}).json()[
            "job_ids"
        ][0],
    )
    default = get_job(_post(client, ["a.mp4"]).json()["job_ids"][0])

    assert (picked.params["export"], picked.params["mirror"]) == ("iphone17", True)
    assert (default.params["export"], default.params["mirror"]) == ("capcut", False)
    recreated = json.loads(clone._card(picked, []).params_json)
    assert (recreated["export"], recreated["mirror"]) == ("iphone17", True)


@pytest.mark.usefixtures("fake_runs")
def test_unknown_export_is_rejected_before_anything_runs(client):
    before = len(list_jobs())

    r = _post(client, ["a.mp4"], {"export": "nokia3310"})

    assert r.status_code == 400
    assert len(list_jobs()) == before


def test_original_export_returns_the_generation_untouched(monkeypatch):
    result = [ResultFile(name="v.mp4", path="/x/v.mp4", remote_url="https://r/v")]
    _generated(monkeypatch, result)

    assert _run_clone("/x", export="original") == result


def test_export_keeps_a_remote_only_result(monkeypatch):
    result = [ResultFile(name="v.mp4", path=None, remote_url="https://r/v")]
    _generated(monkeypatch, result)

    assert _run_clone("/x", export="capcut") == result


@pytest.mark.heavy
def test_capcut_export_serves_the_capcut_copy(tmp_path, monkeypatch):
    src = _clip(tmp_path / "gen.mp4", 2)
    _generated(
        monkeypatch,
        [ResultFile(name=src.name, path=str(src), remote_url="https://r")],
    )
    assets = tmp_path / "assets"

    [result] = _run_clone(str(assets), export="capcut")

    out = Path(result.path)
    assert result == ResultFile(name="gen_capcut.mp4", path=str(out), remote_url=None)
    assert out.exists()
    assert src.exists()
    assert [p.name.split("__", 1)[1] for p in assets.iterdir()] == [out.name]


def test_device_export_serves_the_device_copy(tmp_path, monkeypatch):
    src = tmp_path / "gen.mp4"
    src.write_bytes(b"video")
    _generated(
        monkeypatch,
        [ResultFile(name=src.name, path=str(src), remote_url="https://r")],
    )
    monkeypatch.setattr(
        exports_module,
        "record",
        lambda s, d, *_a: d.write_bytes(s.read_bytes()),
    )

    [result] = _run_clone(str(tmp_path / "assets"), export="iphone17")

    out = tmp_path / "gen_iphone17.mov"
    assert result == ResultFile(name=out.name, path=str(out), remote_url=None)


def test_a_failed_export_is_tried_again_and_never_delivers_the_raw_video(monkeypatch):
    result = [ResultFile(name="v.mp4", path="/x/v.mp4", remote_url="https://r/v")]
    _generated(monkeypatch, result)
    tries = []

    def broken(*_a, **_k):
        tries.append(1)
        msg = "ffmpeg failed: boom"
        raise RuntimeError(msg)

    monkeypatch.setattr(exports_module, "apply_preset", broken)

    with pytest.raises(clone.ExportFailedError) as failed:
        _run_clone("/x", export="capcut")

    assert len(tries) == 3
    assert failed.value.keep_request, "recovery exports it again, unpaid"
    assert str(failed.value).startswith("Export failed")


def test_the_export_tries_follow_the_setting(monkeypatch):
    monkeypatch.setenv("OFM_EXPORT_ATTEMPTS", "5")
    _generated(monkeypatch, [ResultFile(name="v.mp4", path="/x/v.mp4")])
    tries = []

    def broken(*_a, **_k):
        tries.append(1)
        raise RuntimeError

    monkeypatch.setattr(exports_module, "apply_preset", broken)

    with pytest.raises(clone.ExportFailedError):
        _run_clone("/x", export="capcut")

    assert len(tries) == 5


def test_jobs_from_before_export_keep_their_capcut_choice(monkeypatch):
    result = [ResultFile(name="v.mp4", path=None, remote_url="https://r/v")]
    _generated(monkeypatch, result)
    seen = []
    monkeypatch.setattr(
        clone_export,
        "exported_file",
        lambda r, export, _o, _root: seen.append(export) or r,
    )

    _run_clone("/x", capcut=True)
    _run_clone("/x", capcut=False)

    assert seen == ["capcut", "original"]


def _pricing(client):
    html = client.get("/clone").text
    raw = re.search(r"data-pricing='([^']*)'", html).group(1)
    return json.loads(html_lib.unescape(raw))


def test_form_carries_each_providers_cost_rates_from_settings(client, monkeypatch):
    monkeypatch.setenv("OFM_CLONE_CREDITS_PER_VIDEO_S", '{"720P": 40.0}')
    monkeypatch.setenv("OFM_KIE_USD_PER_CREDIT", "0.004")
    monkeypatch.setenv("OFM_CLONE_HF_CREDITS_PER_VIDEO_S", '{"720P": 2.0}')

    pricing = _pricing(client)

    assert set(pricing) == set(clone.CLONE_TARGETS), "every clone provider is priced"
    assert pricing["fake"]["credits_per_video_s"] == {
        "480P": 0.005,
        "720P": 0.01,
        "1080P": 0.02,
    }
    assert pricing["fake"]["unit"] == "USD"
    assert pricing["kie"]["credits_per_video_s"] == {"720P": 40.0}
    assert pricing["kie"]["usd_per_credit"] == 0.004
    assert pricing["kie"]["max_reference_s"] == 15
    assert pricing["higgsfield"]["credits_per_video_s"] == {"720P": 2.0}
    assert pricing["higgsfield"]["max_reference_s"] == 15
    assert pricing["runninghub"]["unit"] == "USD"
    assert pricing["elyum"]["unit"] == "USD"
    assert pricing["apiyi"]["unit"] == "USD"
    assert 'id="clone-cost"' in client.get("/clone").text


def _usd_per_video_s(price: dict, resolution: str) -> float:
    return price["credits_per_video_s"][resolution] * price["usd_per_credit"]


def test_higgsfield_default_rate_matches_the_measured_runs(client):
    price = _pricing(client)["higgsfield"]

    assert 67 * _usd_per_video_s(price, "720P") == pytest.approx(29, abs=0.1)


@pytest.mark.parametrize(
    ("provider", "usd_per_billed_s"),
    [("kie", 0.08), ("runninghub", 0.07), ("elyum", 0.0792), ("apiyi", 0.0588)],
)
def test_billed_by_video_plus_result_costs_twice_the_rate_per_source_second(
    client,
    provider,
    usd_per_billed_s,
):
    price = _pricing(client)[provider]

    assert _usd_per_video_s(price, "720P") == pytest.approx(2 * usd_per_billed_s)
    assert _usd_per_video_s(price, "480P") == pytest.approx(usd_per_billed_s)
    assert _usd_per_video_s(price, "1080P") == pytest.approx(4 * usd_per_billed_s)
