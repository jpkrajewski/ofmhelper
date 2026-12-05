# Copyright (C) 2026 jpkrajewski

import io
import json
import os
import secrets
import shutil
import subprocess
import time
from decimal import Decimal
from pathlib import Path
from types import MappingProxyType
from typing import Any

import pytest
from fastapi.testclient import TestClient
from httpx import Response
from idempotent import keyed
from PIL import Image
from redis.exceptions import RedisError
from rq.timeouts import JobTimeoutException
from signin import ADMIN_EMAIL, make_user, sign_in

from ofmhelpers.background import recovery
from ofmhelpers.config import settings
from ofmhelpers.db.jobs.store import (
    create_job,
    get_job,
    list_jobs,
    record_failure,
    reopen_settled,
)
from ofmhelpers.db.users.schema import Role
from ofmhelpers.features.assets import store as task_helper_uploads
from ofmhelpers.features.clone_long import service as clone_long_service
from ofmhelpers.features.clone_long.constants import CloneLongTask
from ofmhelpers.features.clone_long.domain.enums import JobState, PieceState
from ofmhelpers.features.clone_long.domain.models import JobRecord, VideoRequest
from ofmhelpers.features.clone_long.domain.planner import VideoPlanner
from ofmhelpers.features.clone_long.errors import (
    LeaseLostError,
    TransitionError,
)
from ofmhelpers.features.clone_long.infrastructure import (
    asset_registry,
    provider_gateway,
)
from ofmhelpers.features.clone_long.infrastructure.ffmpeg import VideoTools
from ofmhelpers.features.clone_long.infrastructure.provider_gateway import (
    long_clone_targets,
)
from ofmhelpers.features.clone_long.infrastructure.repository import (
    SqlWorkflowRepository,
)
from ofmhelpers.features.clone_long.infrastructure.workspace import Workspace, work_root
from ofmhelpers.features.clone_long.jobs import handlers as clone_long_handlers
from ofmhelpers.features.clone_long.jobs.handlers import (
    reconcile_long_clones,
    run_long_clone,
    step_time_limit,
)
from ofmhelpers.features.clone_long.page import CardAction, cards
from ofmhelpers.features.clone_pricing.targets import CloneTarget
from ofmhelpers.features.jobs.runner import Deferred, run_job
from ofmhelpers.integrations.ai_providers import tasks
from ofmhelpers.integrations.ai_providers.apiyi.provider import ApiyiProvider
from ofmhelpers.integrations.ai_providers.base import Provider, TaskState
from ofmhelpers.integrations.ai_providers.errors import (
    ProviderAuthError,
    ProviderRateLimitError,
    ProviderUnavailableError,
)
from ofmhelpers.integrations.ai_providers.fake.constants import ChaosFailure
from ofmhelpers.integrations.ai_providers.higgsfield.provider import HiggsfieldProvider
from ofmhelpers.integrations.ai_providers.kie.provider import KieProvider
from ofmhelpers.web.main import app
lazy from ofmhelpers.integrations.ai_providers.spec import ModelSpec

NEW = json.dumps([{"kind": "new"}])
KEY = "secret-key-123"
TARGETS = long_clone_targets()
PROVIDERS: dict[str, type[Provider]] = {
    "kie": KieProvider,
    "higgsfield": HiggsfieldProvider,
    "apiyi": ApiyiProvider,
}


@pytest.fixture(autouse=True)
def roots(tmp_path, monkeypatch):
    monkeypatch.setattr(task_helper_uploads, "assets_root", lambda: tmp_path / "assets")
    monkeypatch.setenv("OFM_UPLOADS_ROOT", str(tmp_path / "uploads"))
    monkeypatch.setenv("OFM_AIGEN_OUT_DIR", str(tmp_path / "out"))
    monkeypatch.setenv("OFM_CLONE_CREDITS_PER_VIDEO_S", '{"720P": 32.78}')
    monkeypatch.setenv("OFM_KIE_USD_PER_CREDIT", "0.005")


@pytest.fixture
def client():
    c = TestClient(app)
    sign_in(c)
    yield c
    c.close()


@pytest.fixture
def admin():
    c = TestClient(app)
    sign_in(c, ADMIN_EMAIL, Role.ADMIN)
    yield c
    c.close()


def _clip(dest: Path, seconds: float, size: str = "64x36") -> Path:
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            f"testsrc=size={size}:rate=10:duration={seconds}",
            "-pix_fmt",
            "yuv420p",
            str(dest),
        ],
        check=True,
    )
    return dest


def _size(path: Path) -> tuple[int, int]:
    out = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            "v",
            "-show_entries",
            "stream=width,height",
            "-of",
            "csv=p=0",
            str(path),
        ],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    width, height = out.strip().split(",")
    return int(width), int(height)


def _length(path: Path) -> float:
    return VideoTools(20).length(path)


class Wire:
    def __init__(self, generated: Path) -> None:
        self.generated = generated
        self.keys: list[str] = []
        self.payloads: list[dict[str, Any]] = []
        self.answers: dict[str, TaskState] = {}
        self.downloads: list[str] = []
        self.broken_downloads = 0
        self.limited_submits = 0
        self.refused: list[str] = []
        self.cost_usd: float | None = None

    def install(
        self,
        monkeypatch: pytest.MonkeyPatch,
        provider_cls: type[Provider],
    ) -> None:
        monkeypatch.setattr(provider_cls, "upload", self.upload)
        monkeypatch.setattr(provider_cls, "submit", self.submit)
        monkeypatch.setattr(provider_cls, "status", self.status)
        monkeypatch.setattr(provider_cls, "download", self.download)

    def upload(self, path: Path, max_bytes: int | None = None) -> str:
        del max_bytes
        return f"https://up/{path.name}"

    def submit(
        self,
        spec: ModelSpec,
        payload: dict[str, Any],
        idempotency_key: str,
    ) -> str:
        del spec
        if self.limited_submits > 0:
            self.limited_submits -= 1
            self.refused.append(idempotency_key)
            msg = "kie.ai: too many requests"
            raise ProviderRateLimitError(msg)
        self.keys.append(idempotency_key)
        self.payloads.append(payload)
        return f"t{len(self.keys)}"

    def status(self, task_id: str) -> TaskState:
        answer = self.answers.get(task_id)
        if answer is not None:
            return answer
        return TaskState(
            state="done",
            urls=[f"https://res/{task_id}.mp4"],
            cost_usd=self.cost_usd,
        )

    def download(self, url: str, dest: Path) -> Path:
        self.downloads.append(url)
        if self.broken_downloads > 0:
            self.broken_downloads -= 1
            msg = "kie.ai: could not download"
            raise ProviderUnavailableError(msg)
        dest.write_bytes(self.generated.read_bytes())
        return dest


def _wire(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    provider_cls: type[Provider] = KieProvider,
    size: str = "64x36",
) -> Wire:
    wire = Wire(_clip(tmp_path / "g.mp4", 2, size))
    wire.install(monkeypatch, provider_cls)
    return wire


def _png() -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (8, 8)).save(out, "PNG")
    return out.getvalue()


def _post(
    client: TestClient,
    video: Path | None,
    data: dict[str, str] | None = None,
    images: int = 1,
    image: bytes | None = None,
) -> Response:
    picture = _png() if image is None else image
    files: list[tuple[str, tuple[str, bytes, str]]] = []
    for index in range(images):
        upload = ("image", (f"face{index}.png", picture, "image/png"))
        files.append(upload)
    if video is not None:
        files.append(("video", (video.name, video.read_bytes(), "video/mp4")))
    form: dict[str, str] = {
        "api_key": KEY,
        "provider": "kie",
        "image_manifest": json.dumps([{"kind": "new"}] * images),
        "video_manifest": NEW if video is not None else "[]",
    }
    form.update(data or {})
    return client.post("/clone-long/run", headers=keyed(), data=form, files=files)


def _start(
    client: TestClient,
    tmp_path: Path,
    seconds: float,
    size: str = "64x36",
    data: dict[str, str] | None = None,
) -> str:
    response = _post(client, _clip(tmp_path / "long.mp4", seconds, size), data)
    assert response.status_code == 202, response.text
    return response.json()["job_id"]


def _continue(
    client: TestClient,
    job_id: str,
    index: int,
    api_key: str = "",
    regenerate: int | None = None,
) -> Response:
    form = {"index": str(index), "api_key": api_key}
    if regenerate is not None:
        form["regenerate"] = str(regenerate)
    return client.post(
        f"/clone-long/jobs/{job_id}/pieces",
        headers=keyed(),
        data=form,
    )


def _workflow(job_id: str) -> JobRecord:
    found = SqlWorkflowRepository().get(job_id)
    assert found is not None
    return found


def _cut_off_mid_step(job_id: str) -> JobRecord:
    job = _workflow(job_id)
    assert reopen_settled(job_id) is True
    repository = SqlWorkflowRepository()
    repository.transition(job, JobState.GENERATING)
    assert repository.claim(job, 0) is True
    return job


def _remember(job_id: str, part: int, task_id: str) -> None:
    tasks.remember(
        tasks.ProviderTask(
            job_id=job_id,
            part=part,
            provider="kie",
            model=TARGETS["kie"].spec.key,
            task_id=task_id,
            api_key=KEY,
        ),
    )


def _last_parts(urls: list[str]) -> list[str]:
    names: list[str] = []
    for url in urls:
        name = url.rsplit("/", 1)[-1]
        names.append(name)
    return names


def _stored_names(tmp_path: Path) -> set[str]:
    names: set[str] = set()
    for path in (tmp_path / "assets").rglob("*.mp4"):
        names.add(path.name.split("__", 1)[-1])
    return names


def _request(tmp_path: Path) -> VideoRequest:
    return VideoRequest(
        provider="kie",
        model=TARGETS["kie"].model,
        prompt="p",
        source_image=str(tmp_path / "face.png"),
        source_video=str(tmp_path / "long.mp4"),
        width=64,
        height=36,
        duration=10,
        resolution="720P",
        audio=True,
        chain=True,
        colour_match=True,
    )


def test_run_rejects_invalid_image_content(client):
    before = len(list_jobs())

    r = _post(client, None, image=b"not an image")

    assert r.status_code == 422
    assert len(list_jobs()) == before


def test_the_page_offers_one_image_one_video_and_the_prices(client):
    html = client.get("/clone-long").text

    assert 'href="/clone-long"' in html
    assert 'data-field="image" data-kind="image" data-max="1"' in html
    assert 'data-field="video" data-kind="video" data-max="1"' in html
    assert 'data-prefix="/clone-long"' in html
    assert "No long clones yet" in html
    assert "export" not in html.lower().split("<form", 1)[1].split("</form>", 1)[0]
    rates = json.loads(
        html.split("data-rates='", 1)[1].split("'", 1)[0].replace("&#34;", '"'),
    )
    assert set(rates) == set(TARGETS)
    assert rates["kie"] == {
        "credits_per_s": {"720P": 32.78},
        "usd_per_credit": 0.005,
        "billable": True,
        "max_piece_s": TARGETS["kie"].max_reference_s,
    }
    assert "data-max-piece" not in html


@pytest.mark.slow
@pytest.mark.usefixtures("fake_externals")
@pytest.mark.parametrize("provider", list(PROVIDERS))
def test_a_16_9_video_is_made_one_piece_per_continue_and_comes_out_16_9(
    client,
    tmp_path,
    monkeypatch,
    provider,
):
    wire = _wire(monkeypatch, tmp_path, PROVIDERS[provider], "1280x720")
    target = TARGETS[provider]

    job_id = _start(client, tmp_path, 32, "1280x720", {"provider": provider})

    first = get_job(job_id)
    assert first.status == "done", first.error
    assert _workflow(job_id).state == JobState.AWAITING_CONTINUE
    [joined] = first.result_files()
    assert _length(Path(joined.path)) == pytest.approx(2, abs=0.3)
    [card] = cards([first])
    continuing, regenerating = card.actions
    assert continuing.index == 1
    assert continuing.label.startswith("Continue · $")
    assert (regenerating.index, regenerating.regenerate) == (0, 1)
    assert regenerating.label.startswith("Regenerate · $")

    assert _continue(client, job_id, 1).status_code == 202
    assert _workflow(job_id).state == JobState.AWAITING_CONTINUE
    assert _continue(client, job_id, 2).status_code == 202

    job = get_job(job_id)
    assert job.status == "done", job.error
    assert _workflow(job_id).state == JobState.SUCCEEDED
    assert wire.keys == [job_id, f"{job_id}:1", f"{job_id}:2"]
    durations: list[int] = []
    videos: list[str] = []
    for payload in wire.payloads:
        durations.append(payload["duration"])
        videos.extend(_last_parts(payload[target.video]))
        assert payload["aspect_ratio"] == "16:9"
        assert payload[target.audio] is False
        assert payload[target.images][0].endswith("face0.png")
        assert payload["prompt"]
    assert durations == [11, 11, 10]
    assert videos == ["piece_0.mp4", "piece_1.mp4", "piece_2.mp4"]
    [result] = job.result_files()
    assert result.name == f"clone_long_{job_id}.mp4"
    assert _size(Path(result.path)) == (1280, 720)
    assert _length(Path(result.path)) == pytest.approx(6, abs=0.3)
    assert (work_root() / job_id).is_dir()
    assert tasks.of_job(job_id) == []
    outputs: list[str] = []
    for path in (tmp_path / "out").rglob("*.mp4"):
        name = path.name
        outputs.append(name)
    assert outputs == [result.name]
    assert _stored_names(tmp_path) == {"long.mp4", result.name}


@pytest.mark.slow
def test_a_4_5_video_is_made_at_3_4_and_comes_out_4_5(client, tmp_path, monkeypatch):
    wire = _wire(monkeypatch, tmp_path, size="768x1024")

    job_id = _start(client, tmp_path, 20, "1080x1350")
    assert _continue(client, job_id, 1).status_code == 202

    job = get_job(job_id)
    assert job.status == "done", job.error
    assert (job.params["width"], job.params["height"]) == (1080, 1350)
    ratios: set[str] = set()
    for payload in wire.payloads:
        ratios.add(payload["aspect_ratio"])
    assert ratios == {"3:4"}
    [result] = job.result_files()
    assert _size(Path(result.path)) == (818, 1024)


@pytest.mark.slow
def test_the_price_is_the_servers_and_the_key_is_never_stored(
    client,
    tmp_path,
    monkeypatch,
):
    _wire(monkeypatch, tmp_path)

    job_id = _start(
        client,
        tmp_path,
        32,
        data={"credits": "1", "usd": "0.01", "pieces": "1"},
    )

    job = get_job(job_id)
    assert job.params["pieces"] == 3
    assert job.params["credits"] == pytest.approx(32 * 32.78, abs=0.2)
    assert job.params["usd"] == pytest.approx(5.24, abs=0.01)
    assert KEY not in json.dumps(job.params)
    page = client.get("/clone-long").text
    assert "Wan 3.0 · 3 pieces · $5.24" in page


@pytest.mark.parametrize(
    ("change", "detail"),
    [
        ({"api_key": ""}, "API key is required"),
        ({"provider": "openai"}, "That provider cannot clone"),
        ({"resolution": "4K"}, "Unknown resolution"),
    ],
)
def test_a_bad_form_queues_nothing(client, tmp_path, change, detail):
    before = len(list_jobs())
    r = _post(client, _clip(tmp_path / "v.mp4", 3), change)
    assert (r.status_code, r.json()["detail"]) == (400, detail)
    assert len(list_jobs()) == before


def test_exactly_one_image_and_one_video(client, tmp_path):
    before = len(list_jobs())
    two = _post(client, _clip(tmp_path / "v.mp4", 3), images=2)
    none = _post(client, None)
    assert (two.status_code, two.json()["detail"]) == (400, "Pick one subject image")
    assert (none.status_code, none.json()["detail"]) == (400, "Pick one video")
    assert len(list_jobs()) == before


def test_a_video_over_the_longest_queues_nothing(client, tmp_path, monkeypatch):
    monkeypatch.setenv("OFM_CLONE_LONG_MAX_S", "20")
    before = len(list_jobs())
    r = _post(client, _clip(tmp_path / "v.mp4", 25))
    assert (r.status_code, r.json()["detail"]) == (
        400,
        "The video is 25 s; the longest is 20 s",
    )
    assert len(list_jobs()) == before


def test_an_unreadable_video_queues_nothing(client, tmp_path):
    broken = tmp_path / "broken.mp4"
    broken.write_bytes(b"not a video")
    before = len(list_jobs())
    r = _post(client, broken)
    assert (r.status_code, r.json()["detail"]) == (
        400,
        "Could not read the video's length",
    )
    assert len(list_jobs()) == before


def test_another_user_never_sees_a_run(client, tmp_path, monkeypatch):
    _wire(monkeypatch, tmp_path)
    job_id = _post(client, _clip(tmp_path / "v.mp4", 3)).json()["job_id"]
    other = TestClient(app)
    sign_in(other, "someone.else@example.com")
    assert other.get(f"/clone-long/jobs/{job_id}/status").status_code == 404
    assert other.get(f"/clone-long/files/{job_id}/0").status_code == 404
    assert job_id not in other.get("/clone-long").text
    other.close()


@pytest.mark.slow
def test_a_piece_whose_wait_times_out_is_finished_by_the_sweep_unpaid(
    client,
    tmp_path,
    monkeypatch,
):
    wire = _wire(monkeypatch, tmp_path)
    job_id = _start(client, tmp_path, 20)
    monkeypatch.setenv("OFM_AIGEN_VIDEO_POLL_TIMEOUT_S", "0")
    monkeypatch.setenv("OFM_CLONE_LONG_PIECE_RETRY_INITIAL_S", "0")

    assert _continue(client, job_id, 1).status_code == 202

    waiting = _workflow(job_id)
    assert waiting.state == JobState.RETRY_WAIT
    assert waiting.pieces[1].state == PieceState.RETRY_WAIT
    assert waiting.pieces[1].provider_task_id == "t2"
    assert waiting.next_retry_at is not None
    assert waiting.next_retry_at <= time.time()
    assert get_job(job_id).status == "running"
    kept: list[str] = []
    for generation in get_job(job_id).meta.generations:
        task_id = generation.task_id
        kept.append(task_id)
    assert kept == ["t1", "t2"]
    assert tasks.recall(job_id, 1) is not None
    monkeypatch.delenv("OFM_AIGEN_VIDEO_POLL_TIMEOUT_S")

    assert reconcile_long_clones() == 1

    assert _workflow(job_id).state == JobState.SUCCEEDED
    assert get_job(job_id).status == "done"
    assert wire.keys == [job_id, f"{job_id}:1"]
    assert tasks.of_job(job_id) == []


@pytest.mark.slow
def test_a_refused_piece_keeps_the_paid_ones_and_retry_sends_only_it_again(
    client,
    tmp_path,
    monkeypatch,
):
    wire = _wire(monkeypatch, tmp_path)
    wire.cost_usd = 0.4
    wire.answers["t2"] = TaskState(state="failed", error="flagged as sensitive")
    job_id = _start(client, tmp_path, 20)

    assert _continue(client, job_id, 1).status_code == 202

    refused = _workflow(job_id)
    assert refused.state == JobState.REFUSED
    assert refused.pieces[1].state == PieceState.REFUSED
    job = get_job(job_id)
    assert job.status == "failed"
    assert "flagged as sensitive" in job.error
    assert Workspace(job_id, VideoTools(20)).result(0).is_file()
    costs: dict[str, float | None] = {}
    for generation in job.meta.generations:
        costs[generation.task_id] = generation.cost_usd
    assert costs == {"t1": 0.4, "t2": None}
    assert job.cost_usd == Decimal("0.4")
    assert tasks.of_job(job_id) == []
    [card] = cards([job])
    [retry] = card.actions
    assert retry.index == 1
    assert retry.label.startswith("Retry · $")

    assert _continue(client, job_id, 1).status_code == 202

    assert _workflow(job_id).state == JobState.SUCCEEDED
    assert wire.keys == [job_id, f"{job_id}:1", f"{job_id}:101"]
    assert _last_parts(wire.payloads[2][TARGETS["kie"].video]) == ["piece_1.mp4"]
    assert get_job(job_id).cost_usd == Decimal("0.8")


@pytest.mark.slow
def test_a_failed_piece_stops_the_run_and_retry_sends_it_again(
    client,
    tmp_path,
    monkeypatch,
):
    wire = _wire(monkeypatch, tmp_path)
    wire.answers["t1"] = TaskState(state="failed", error="Internal error")
    job_id = _start(client, tmp_path, 3)

    failed = _workflow(job_id)
    assert failed.state == JobState.FAILED
    assert failed.pieces[0].state == PieceState.FAILED
    job = get_job(job_id)
    assert job.status == "failed"
    assert "Internal error" in job.error

    assert _continue(client, job_id, 0, KEY).status_code == 202

    assert _workflow(job_id).state == JobState.SUCCEEDED
    assert get_job(job_id).status == "done"
    assert wire.keys == [job_id, f"{job_id}:100"]


@pytest.mark.slow
def test_a_step_cut_off_after_its_piece_was_saved_reuses_that_piece_unpaid(
    client,
    tmp_path,
    monkeypatch,
):
    wire = _wire(monkeypatch, tmp_path)
    job_id = _start(client, tmp_path, 20)
    job = _cut_off_mid_step(job_id)
    saved = Workspace(job_id, VideoTools(20)).result(1)
    shutil.copy(wire.generated, saved)
    piece = job.pieces[1]
    piece.state = PieceState.SUCCEEDED
    piece.attempts = 1
    piece.provider_task_id = "t2"
    piece.output_path = str(saved)
    SqlWorkflowRepository().save_piece(job, piece)

    assert reconcile_long_clones() == 1

    assert _workflow(job_id).state == JobState.SUCCEEDED
    finished = get_job(job_id)
    assert finished.status == "done", finished.error
    assert wire.keys == [job_id]
    [result] = finished.result_files()
    assert _length(Path(result.path)) == pytest.approx(4, abs=0.3)


@pytest.mark.slow
def test_a_step_cut_off_during_its_submit_carries_on_from_the_remembered_task(
    client,
    tmp_path,
    monkeypatch,
):
    wire = _wire(monkeypatch, tmp_path)
    job_id = _start(client, tmp_path, 20)
    job = _cut_off_mid_step(job_id)
    piece = job.pieces[1]
    piece.state = PieceState.SUBMITTING
    piece.attempts = 1
    SqlWorkflowRepository().save_piece(job, piece)
    _remember(job_id, 1, "lost1")

    assert reconcile_long_clones() == 1

    finished = _workflow(job_id)
    assert finished.state == JobState.SUCCEEDED
    assert finished.pieces[1].provider_task_id == "lost1"
    assert get_job(job_id).status == "done"
    assert wire.keys == [job_id]
    assert "https://res/lost1.mp4" in wire.downloads


@pytest.mark.slow
def test_a_failed_join_keeps_the_piece_and_retry_joins_it_unpaid(
    client,
    tmp_path,
    monkeypatch,
):
    monkeypatch.setenv("OFM_CLONE_LONG_ASSEMBLY_RETRY_ATTEMPTS", "1")
    wire = _wire(monkeypatch, tmp_path)
    real_join = VideoTools.join
    joined: list[int] = []

    def join_dies_once(self, parts, dest, shape, work):
        joined.append(len(parts))
        if len(joined) == 1:
            msg = "killed"
            raise RuntimeError(msg)
        return real_join(self, parts, dest, shape, work)

    monkeypatch.setattr(VideoTools, "join", join_dies_once)
    job_id = _start(client, tmp_path, 3)

    failed = _workflow(job_id)
    assert failed.state == JobState.FAILED
    assert failed.pieces[0].state == PieceState.SUCCEEDED
    assert Workspace(job_id, VideoTools(20)).result(0).is_file()
    assert get_job(job_id).error == "killed"
    [card] = cards([get_job(job_id)])
    assert card.actions == [CardAction(label="Retry · free", index=1)]

    assert _continue(client, job_id, 1, KEY).status_code == 202

    assert _workflow(job_id).state == JobState.SUCCEEDED
    assert get_job(job_id).status == "done"
    assert joined == [1, 1]
    assert wire.keys == [job_id]


@pytest.mark.slow
def test_a_failed_registration_is_retried_alone_unpaid(client, tmp_path, monkeypatch):
    monkeypatch.setenv("OFM_CLONE_LONG_ASSEMBLY_RETRY_INITIAL_S", "0")
    wire = _wire(monkeypatch, tmp_path)
    real_register = asset_registry.register_generated_asset
    registered: list[Path] = []
    real_join = VideoTools.join
    joined: list[Path] = []

    def register_fails_once(output, assets_root):
        registered.append(output)
        if len(registered) == 1:
            return None
        return real_register(output, assets_root)

    def join_counted(self, parts, dest, shape, work):
        joined.append(dest)
        return real_join(self, parts, dest, shape, work)

    monkeypatch.setattr(
        asset_registry,
        "register_generated_asset",
        register_fails_once,
    )
    monkeypatch.setattr(VideoTools, "join", join_counted)
    job_id = _start(client, tmp_path, 3)

    waiting = _workflow(job_id)
    assert waiting.state == JobState.RETRY_WAIT
    assert waiting.pieces[0].state == PieceState.SUCCEEDED
    assert get_job(job_id).status == "running"

    assert reconcile_long_clones() == 1

    assert _workflow(job_id).state == JobState.SUCCEEDED
    assert get_job(job_id).status == "done"
    assert len(registered) == 2
    assert len(joined) == 1
    assert wire.keys == [job_id]
    assert tasks.of_job(job_id) == []


@pytest.mark.slow
def test_a_step_cut_off_after_its_piece_was_saved_joins_it_and_waits(
    client,
    tmp_path,
    monkeypatch,
):
    wire = _wire(monkeypatch, tmp_path)
    job_id = _start(client, tmp_path, 32)
    assert len(_workflow(job_id).pieces) == 3
    job = _cut_off_mid_step(job_id)
    saved = job.pieces[1]
    result = Workspace(job_id, VideoTools(20)).result(1)
    shutil.copy(wire.generated, result)
    saved.state = PieceState.SUCCEEDED
    saved.attempts = 1
    saved.provider_task_id = "t2"
    saved.output_path = str(result)
    SqlWorkflowRepository().save_piece(job, saved)

    run_long_clone(job_id, KEY, str(tmp_path / "assets"))

    resumed = _workflow(job_id)
    assert resumed.state == JobState.AWAITING_CONTINUE
    assert resumed.assembled_pieces == 2
    assert resumed.pieces[2].state == PieceState.PENDING
    assert wire.keys == [job_id]


@pytest.mark.slow
def test_a_plan_cut_off_mid_save_gets_its_missing_pieces_on_the_next_step(
    client,
    tmp_path,
    monkeypatch,
):
    wire = _wire(monkeypatch, tmp_path)
    real_save_piece = SqlWorkflowRepository.save_piece
    saves: list[int] = []

    def lease_lost_on_the_second_piece(self, job, piece):
        saves.append(piece.index)
        if len(saves) == 2:
            msg = "lost the lease"
            raise LeaseLostError(msg)
        real_save_piece(self, job, piece)

    with monkeypatch.context() as cut_off:
        cut_off.setattr(
            SqlWorkflowRepository,
            "save_piece",
            lease_lost_on_the_second_piece,
        )
        job_id = _start(client, tmp_path, 20)
    planning = _workflow(job_id)
    assert (planning.state, len(planning.pieces)) == (JobState.PLANNING, 1)
    planning.lease_until = time.time() - 1
    SqlWorkflowRepository().save(planning)

    run_long_clone(job_id, KEY, str(tmp_path / "assets"))

    resumed = _workflow(job_id)
    assert resumed.state == JobState.AWAITING_CONTINUE
    assert resumed.plan is not None
    assert len(resumed.pieces) == resumed.plan.count == 2
    assert wire.keys == [job_id]


@pytest.mark.slow
def test_a_second_worker_leaves_a_run_another_holds_untouched(
    client,
    tmp_path,
    monkeypatch,
):
    wire = _wire(monkeypatch, tmp_path)
    job_id = _start(client, tmp_path, 20)
    repository = SqlWorkflowRepository()
    held = _workflow(job_id)
    repository.transition(held, JobState.GENERATING)
    assert repository.claim(held, 600) is True
    before = _workflow(job_id)

    result = run_long_clone(job_id, KEY, str(tmp_path / "assets"))

    assert isinstance(result, Deferred)
    assert _workflow(job_id) == before
    assert wire.keys == [job_id]


@pytest.mark.slow
def test_a_step_that_could_not_take_the_run_leaves_its_cost_to_the_holder(
    client,
    tmp_path,
    monkeypatch,
):
    _wire(monkeypatch, tmp_path)
    job_id = _start(client, tmp_path, 20)
    repository = SqlWorkflowRepository()
    held = _workflow(job_id)
    repository.transition(held, JobState.GENERATING)
    assert repository.claim(held, 600) is True
    _remember(job_id, 1, "holders-task")
    before = get_job(job_id).meta

    run_job(
        job_id,
        run_long_clone,
        {"job_id": job_id, "api_key": KEY, "assets_root": str(tmp_path / "assets")},
    )

    assert get_job(job_id).meta == before


@pytest.mark.slow
def test_a_worker_that_takes_a_run_over_starts_from_the_pieces_saved_before(
    client,
    tmp_path,
    monkeypatch,
):
    _wire(monkeypatch, tmp_path)
    job_id = _start(client, tmp_path, 20)
    _cut_off_mid_step(job_id)
    holder = _workflow(job_id)
    taker = _workflow(job_id)
    piece = holder.pieces[1]
    piece.attempts = 1
    piece.provider_task_id = "holders-task"
    SqlWorkflowRepository().save_piece(holder, piece)

    assert SqlWorkflowRepository().claim(taker, 600) is True

    assert taker.pieces[1].provider_task_id == "holders-task"


@pytest.mark.slow
def test_a_write_needs_the_lease_the_run_is_held_with(client, tmp_path, monkeypatch):
    _wire(monkeypatch, tmp_path)
    job_id = _start(client, tmp_path, 20)
    repository = SqlWorkflowRepository()
    held = _workflow(job_id)
    repository.transition(held, JobState.GENERATING)
    assert repository.claim(held, 600) is True
    taken_over = _workflow(job_id)
    taken_over.lease_token = "another-worker"
    page = _workflow(job_id)
    page.lease_token = None

    with pytest.raises(LeaseLostError):
        repository.transition(taken_over, JobState.ASSEMBLING)
    with pytest.raises(TransitionError):
        repository.transition(page, JobState.ASSEMBLING)
    repository.transition(held, JobState.ASSEMBLING)

    assert _workflow(job_id).state == JobState.ASSEMBLING


@pytest.mark.slow
def test_a_rate_limited_submit_waits_for_a_later_retry(client, tmp_path, monkeypatch):
    _wire(monkeypatch, tmp_path)
    submits: list[str] = []

    def limited(_self, spec, payload, idempotency_key):
        submits.append(idempotency_key)
        msg = "kie.ai: too many requests"
        raise ProviderRateLimitError(msg)

    monkeypatch.setattr(KieProvider, "submit", limited)

    job_id = _start(client, tmp_path, 3)

    waiting = _workflow(job_id)
    assert waiting.state == JobState.RETRY_WAIT
    assert waiting.pieces[0].state == PieceState.RETRY_WAIT
    assert waiting.next_retry_at is not None
    assert waiting.next_retry_at > time.time()
    assert get_job(job_id).status == "running"
    assert set(submits) == {job_id}
    assert reconcile_long_clones() == 0


@pytest.mark.slow
def test_a_corrupt_piece_is_downloaded_again_before_the_join_unpaid(
    client,
    tmp_path,
    monkeypatch,
):
    wire = _wire(monkeypatch, tmp_path)
    job_id = _start(client, tmp_path, 20)
    first = Workspace(job_id, VideoTools(20)).result(0)
    whole = first.read_bytes()
    first.write_bytes(whole[: len(whole) // 2])

    assert _continue(client, job_id, 1).status_code == 202

    finished = _workflow(job_id)
    assert finished.state == JobState.SUCCEEDED
    assert finished.pieces[0].attempts == 1
    assert finished.pieces[0].provider_task_id == "t1"
    assert wire.keys == [job_id, f"{job_id}:1"]
    assert wire.downloads == [
        "https://res/t1.mp4",
        "https://res/t2.mp4",
        "https://res/t1.mp4",
    ]
    [result] = get_job(job_id).result_files()
    assert _length(Path(result.path)) == pytest.approx(4, abs=0.3)


@pytest.mark.slow
def test_a_double_continue_runs_one_step(client, tmp_path, monkeypatch):
    wire = _wire(monkeypatch, tmp_path)
    job_id = _start(client, tmp_path, 20)

    first = _continue(client, job_id, 1)
    second = _continue(client, job_id, 1)

    assert first.status_code == 202
    assert (second.status_code, second.json()["detail"]) == (
        409,
        "That piece is not the next one: reload the page",
    )
    assert wire.keys == [job_id, f"{job_id}:1"]


@pytest.mark.slow
def test_a_continue_for_a_piece_that_is_not_next_is_refused(
    client,
    tmp_path,
    monkeypatch,
):
    wire = _wire(monkeypatch, tmp_path)
    job_id = _start(client, tmp_path, 20)

    stale = _continue(client, job_id, 0)
    ahead = _continue(client, job_id, 5)

    assert (stale.status_code, ahead.status_code) == (409, 409)
    assert _workflow(job_id).state == JobState.AWAITING_CONTINUE
    assert wire.keys == [job_id]


@pytest.mark.slow
def test_another_users_continue_is_not_found(client, tmp_path, monkeypatch):
    wire = _wire(monkeypatch, tmp_path)
    job_id = _start(client, tmp_path, 20)
    other = TestClient(app)
    sign_in(other, "someone.else@example.com")

    answer = _continue(other, job_id, 1, KEY)
    other.close()

    assert answer.status_code == 404
    assert _workflow(job_id).state == JobState.AWAITING_CONTINUE
    assert wire.keys == [job_id]


@pytest.mark.slow
def test_a_finished_run_has_every_piece_saved_joined_and_registered(
    client,
    tmp_path,
    monkeypatch,
):
    _wire(monkeypatch, tmp_path)
    job_id = _start(client, tmp_path, 20)

    assert _continue(client, job_id, 1).status_code == 202

    finished = _workflow(job_id)
    assert finished.state == JobState.SUCCEEDED
    plan = finished.plan
    assert plan is not None
    total = 0.0
    states: list[PieceState] = []
    for piece_plan in plan.pieces:
        total += piece_plan.duration
    for piece in finished.pieces:
        state = piece.state
        states.append(state)
    assert total == pytest.approx(finished.request.duration, abs=0.01)
    assert states == [PieceState.SUCCEEDED] * plan.count
    assert finished.assembled_pieces == plan.count
    [result] = get_job(job_id).result_files()
    output = Path(result.path)
    assert finished.output_path == str(output)
    assert _size(output) == (64, 36)
    assert _length(output) == pytest.approx(4, abs=0.3)
    assert _stored_names(tmp_path) == {"long.mp4", output.name}
    assert (work_root() / job_id).is_dir()


@pytest.mark.slow
@pytest.mark.parametrize("provider", list(PROVIDERS))
@pytest.mark.parametrize("audio", [False, True])
def test_a_pieces_request_follows_the_audio_switch(
    client,
    tmp_path,
    monkeypatch,
    provider,
    audio,
):
    monkeypatch.setenv("OFM_CLONE_LONG_AUDIO", "1" if audio else "0")
    wire = _wire(monkeypatch, tmp_path, PROVIDERS[provider])

    job_id = _start(client, tmp_path, 3, data={"provider": provider})

    assert get_job(job_id).status == "done"
    [payload] = wire.payloads
    assert payload[TARGETS[provider].audio] is audio


@pytest.mark.slow
def test_chained_pieces_go_in_order_each_from_the_last_frame_even_after_the_switch(
    client,
    tmp_path,
    monkeypatch,
):
    monkeypatch.setenv("OFM_CLONE_LONG_CHAIN", "1")
    wire = _wire(monkeypatch, tmp_path)
    images = TARGETS["kie"].images
    job_id = _start(client, tmp_path, 32, data={"prompt": "p"})
    monkeypatch.setenv("OFM_CLONE_LONG_CHAIN", "0")

    assert _continue(client, job_id, 1).status_code == 202
    assert _continue(client, job_id, 2).status_code == 202

    sent_images: list[list[str]] = []
    prompts: list[str] = []
    for payload in wire.payloads:
        sent_images.append(_last_parts(payload[images]))
        prompts.append(payload["prompt"])
    face = sent_images[0][0]
    assert face.endswith("face0.png")
    assert sent_images == [[face], [face, "chain_0.png"], [face, "chain_1.png"]]
    assert prompts == ["p", "p Start video from @Image2", "p Start video from @Image2"]
    assert wire.keys == [job_id, f"{job_id}:1", f"{job_id}:2"]
    [result] = get_job(job_id).result_files()
    assert _length(Path(result.path)) == pytest.approx(6, abs=0.3)
    assert (work_root() / job_id).is_dir()


def test_a_job_stored_before_the_switches_runs_with_all_three_off(tmp_path):
    stored = _request(tmp_path).model_dump(exclude={"chain", "colour_match", "audio"})

    request = VideoRequest.model_validate(stored)

    assert (request.chain, request.colour_match, request.audio) == (False, False, False)


@pytest.mark.slow
def test_a_wrong_key_fails_the_run_and_sends_nothing(client, tmp_path, monkeypatch):
    wire = _wire(monkeypatch, tmp_path)

    def upload(_self, _path, max_bytes=None):
        provider = "kie.ai"
        raise ProviderAuthError(provider)

    monkeypatch.setattr(KieProvider, "upload", upload)

    job_id = _start(client, tmp_path, 3)

    job = get_job(job_id)
    assert (job.status, job.error) == ("failed", "kie.ai: wrong API key")
    assert _workflow(job_id).state == JobState.FAILED
    assert wire.keys == []


@pytest.mark.slow
def test_a_piece_that_fails_to_download_is_finished_by_the_sweep_unpaid(
    client,
    tmp_path,
    monkeypatch,
):
    monkeypatch.setenv("OFM_CLONE_LONG_PIECE_RETRY_INITIAL_S", "0")
    wire = _wire(monkeypatch, tmp_path)
    tries = 1 + len(settings.aigen.download_retry_waits_s)
    wire.broken_downloads = tries

    job_id = _start(client, tmp_path, 3)

    waiting = _workflow(job_id)
    assert waiting.state == JobState.RETRY_WAIT
    assert waiting.pieces[0].state == PieceState.RETRY_WAIT
    assert get_job(job_id).status == "running"

    assert reconcile_long_clones() == 1

    assert _workflow(job_id).state == JobState.SUCCEEDED
    assert get_job(job_id).status == "done"
    assert wire.keys == [job_id]
    assert wire.downloads == ["https://res/t1.mp4"] * (tries + 1)
    assert tasks.of_job(job_id) == []


@pytest.mark.slow
def test_a_big_videos_pieces_go_up_at_most_the_piece_size(
    client,
    tmp_path,
    monkeypatch,
):
    monkeypatch.setenv("OFM_CLONE_LONG_PIECE_MAX_SIDE", "18")
    _wire(monkeypatch, tmp_path)
    pieces: list[tuple[int, int]] = []

    def upload(_self, path, max_bytes=None):
        if path.name.startswith("piece_"):
            pieces.append(_size(path))
        return f"https://up/{path.name}"

    monkeypatch.setattr(KieProvider, "upload", upload)

    job_id = _start(client, tmp_path, 20)
    assert _continue(client, job_id, 1).status_code == 202

    job = get_job(job_id)
    assert job.status == "done", job.error
    assert pieces == [(32, 18), (32, 18)]
    assert (job.params["width"], job.params["height"]) == (64, 36)


@pytest.mark.slow
def test_a_stale_work_folder_is_dropped_by_the_next_run(client, tmp_path, monkeypatch):
    _wire(monkeypatch, tmp_path)
    stale = work_root() / "gone01"
    stale.mkdir(parents=True)
    (stale / "piece_0.mp4").write_bytes(b"cut")
    recent = work_root() / "live01"
    recent.mkdir()
    old = time.time() - 15 * 24 * 3600
    os.utime(stale, (old, old))

    _start(client, tmp_path, 3)

    assert not stale.exists()
    assert recent.is_dir()


@pytest.mark.slow
def test_a_paused_runs_paid_pieces_outlive_the_keep_time(client, tmp_path, monkeypatch):
    _wire(monkeypatch, tmp_path)
    paused = _start(client, tmp_path, 20)
    old = time.time() - 15 * 24 * 3600
    os.utime(work_root() / paused, (old, old))

    _start(client, tmp_path, 3)

    assert _workflow(paused).state == JobState.AWAITING_CONTINUE
    assert Workspace(paused, VideoTools(20)).result(0).is_file()


@pytest.mark.slow
def test_a_submit_resumed_after_a_wait_keeps_its_slot(client, tmp_path, monkeypatch):
    monkeypatch.setenv("OFM_CLONE_LONG_PIECE_RETRY_INITIAL_S", "0")
    wire = _wire(monkeypatch, tmp_path)
    tries = 1 + len(settings.aigen.rate_limit_waits_s)
    job_id = _start(client, tmp_path, 20)
    wire.limited_submits = tries

    assert _continue(client, job_id, 1).status_code == 202

    waiting = _workflow(job_id)
    assert waiting.state == JobState.RETRY_WAIT
    assert waiting.pieces[1].state == PieceState.RETRY_WAIT
    assert waiting.pieces[1].attempts == 1

    assert reconcile_long_clones() == 1

    finished = _workflow(job_id)
    assert finished.state == JobState.SUCCEEDED
    assert finished.pieces[1].attempts == 1
    assert wire.refused == [f"{job_id}:1"] * tries
    assert wire.keys == [job_id, f"{job_id}:1"]


@pytest.mark.slow
def test_a_lost_submit_a_provider_cannot_find_again_is_never_sent_again(
    client,
    tmp_path,
    monkeypatch,
):
    wire = _wire(monkeypatch, tmp_path)
    submits: list[str] = []

    def lost(_self, spec, payload, idempotency_key):
        submits.append(idempotency_key)
        msg = "kie.ai unreachable: ReadTimeout"
        raise ProviderUnavailableError(msg)

    monkeypatch.setattr(KieProvider, "submit", lost)

    job_id = _start(client, tmp_path, 3)

    failed = _workflow(job_id)
    assert failed.state == JobState.FAILED
    assert failed.pieces[0].state == PieceState.FAILED
    job = get_job(job_id)
    assert job.status == "failed"
    assert job.error == (
        "kie.ai did not answer: the piece may have been made; not sent again"
    )
    assert reconcile_long_clones() == 0
    assert submits == [job_id]
    [card] = cards([job])
    assert card.actions == [
        CardAction(label="Retry · may bill again · $0.49", index=0),
    ]
    monkeypatch.setattr(KieProvider, "submit", wire.submit)

    assert _continue(client, job_id, 0, KEY).status_code == 202

    assert _workflow(job_id).state == JobState.SUCCEEDED
    assert wire.keys == [f"{job_id}:100"]


@pytest.mark.slow
def test_a_piece_that_never_downloads_fails_after_its_attempts_unpaid(
    client,
    tmp_path,
    monkeypatch,
):
    monkeypatch.setenv("OFM_CLONE_LONG_PIECE_RETRY_INITIAL_S", "0")
    monkeypatch.setenv("OFM_CLONE_LONG_PIECE_RETRY_ATTEMPTS", "3")
    wire = _wire(monkeypatch, tmp_path)
    wire.broken_downloads = 1000
    job_id = _start(client, tmp_path, 3)
    assert (_workflow(job_id).state, _workflow(job_id).attempts) == (
        JobState.RETRY_WAIT,
        1,
    )

    assert reconcile_long_clones() == 1
    assert _workflow(job_id).attempts == 2
    assert reconcile_long_clones() == 1

    failed = _workflow(job_id)
    assert (failed.state, failed.attempts) == (JobState.FAILED, 3)
    assert failed.pieces[0].state == PieceState.FAILED
    assert failed.pieces[0].provider_task_id == "t1"
    assert get_job(job_id).status == "failed"
    assert reconcile_long_clones() == 0
    assert wire.keys == [job_id]


@pytest.mark.slow
def test_a_waiting_piece_nobody_has_a_key_for_fails_asking_for_one(
    client,
    tmp_path,
    monkeypatch,
):
    monkeypatch.setenv("OFM_CLONE_LONG_PIECE_RETRY_INITIAL_S", "0")
    wire = _wire(monkeypatch, tmp_path)
    wire.limited_submits = 1 + len(settings.aigen.rate_limit_waits_s)
    job_id = _start(client, tmp_path, 3)
    assert _workflow(job_id).state == JobState.RETRY_WAIT

    assert reconcile_long_clones() == 0

    assert _workflow(job_id).state == JobState.FAILED
    job = get_job(job_id)
    assert (job.status, job.error) == (
        "failed",
        "API key needed: open the card and Retry",
    )
    [card] = cards([job])
    [retry] = card.actions
    assert retry.index == 0
    assert retry.label.startswith("Retry · $")

    assert _continue(client, job_id, 0, KEY).status_code == 202

    assert _workflow(job_id).state == JobState.SUCCEEDED
    assert _workflow(job_id).pieces[0].attempts == 1
    assert wire.keys == [job_id]


@pytest.mark.slow
def test_a_failed_join_with_pieces_left_is_retried_free(client, tmp_path, monkeypatch):
    monkeypatch.setenv("OFM_CLONE_LONG_ASSEMBLY_RETRY_ATTEMPTS", "1")
    wire = _wire(monkeypatch, tmp_path)
    real_join = VideoTools.join
    joined: list[int] = []

    def join_dies_the_second_time(self, parts, dest, shape, work):
        joined.append(len(parts))
        if len(joined) == 2:
            msg = "killed"
            raise RuntimeError(msg)
        return real_join(self, parts, dest, shape, work)

    monkeypatch.setattr(VideoTools, "join", join_dies_the_second_time)
    job_id = _start(client, tmp_path, 32)
    assert _continue(client, job_id, 1).status_code == 202

    failed = _workflow(job_id)
    assert failed.state == JobState.FAILED
    assert failed.pieces[2].state == PieceState.PENDING
    [card] = cards([get_job(job_id)])
    assert card.actions == [CardAction(label="Retry · free", index=2)]

    assert _continue(client, job_id, 2).status_code == 202

    assert _workflow(job_id).state == JobState.AWAITING_CONTINUE
    assert joined == [1, 2, 2]
    assert wire.keys == [job_id, f"{job_id}:1"]


def test_one_piece_says_piece_on_its_card(client, tmp_path, monkeypatch):
    _wire(monkeypatch, tmp_path)
    job_id = _start(client, tmp_path, 3)

    page = client.get("/clone-long").text

    assert get_job(job_id).status == "done"
    assert _workflow(job_id).state == JobState.SUCCEEDED
    assert "Wan 3.0 · 1 piece · $" in page
    assert "1 pieces" not in page


def test_a_step_has_one_time_limit_whatever_the_videos_length(monkeypatch):
    monkeypatch.setenv("OFM_RQ_JOB_TIMEOUT_S", "2700")
    monkeypatch.setenv("OFM_AIGEN_VIDEO_POLL_TIMEOUT_S", "1800")
    monkeypatch.setenv("OFM_CLONE_LONG_FFMPEG_TIMEOUT_S", "900")

    assert step_time_limit() == 2700 + 1800 + 3 * 900


def test_recovery_leaves_a_running_long_clone_to_its_own_sweep(tmp_path, monkeypatch):
    job_id = create_job(
        CloneLongTask.RUN,
        _request(tmp_path).model_dump(),
        actor=str(make_user().id),
    )
    _remember(job_id, 0, "t1")
    queued: list[str] = []

    class Line:
        def __init__(self, name) -> None:
            self.name = name

        def put(self, _run, args, **_options) -> None:
            queued.append(args[0])

    monkeypatch.setattr(recovery, "JobQueue", Line)

    assert recovery.run_recovery_once()[job_id] == "swept"

    assert queued == []
    assert get_job(job_id).status == "running"
    assert tasks.recall(job_id) is not None


def _sound_only(dest: Path) -> Path:
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:duration=2",
            "-c:a",
            "aac",
            str(dest),
        ],
        check=True,
    )
    return dest


def _joined(job_id: str) -> Path:
    [result] = get_job(job_id).result_files()
    return Path(result.path)


@pytest.mark.slow
def test_regenerate_makes_the_last_piece_again_on_a_new_slot_and_keeps_every_piece(
    client,
    tmp_path,
    monkeypatch,
):
    wire = _wire(monkeypatch, tmp_path)
    job_id = _start(client, tmp_path, 32)
    assert _continue(client, job_id, 1).status_code == 202
    [card] = cards([get_job(job_id)])
    assert card.actions == [
        CardAction(label="Continue · $1.64", index=2),
        CardAction(label="Regenerate · $1.80", index=1, regenerate=1),
    ]

    assert _continue(client, job_id, 1, regenerate=1).status_code == 202

    made_again = _workflow(job_id)
    assert made_again.state == JobState.AWAITING_CONTINUE
    assert (made_again.pieces[1].attempts, made_again.pieces[1].provider_task_id) == (
        2,
        "t3",
    )
    assert wire.keys == [job_id, f"{job_id}:1", f"{job_id}:101"]
    assert _last_parts(wire.payloads[2][TARGETS["kie"].video]) == ["piece_1.mp4"]
    assert _length(_joined(job_id)) == pytest.approx(4, abs=0.3)

    assert _continue(client, job_id, 2).status_code == 202

    assert _workflow(job_id).state == JobState.SUCCEEDED
    assert wire.keys == [job_id, f"{job_id}:1", f"{job_id}:101", f"{job_id}:2"]
    assert _length(_joined(job_id)) == pytest.approx(6, abs=0.3)


@pytest.mark.slow
def test_a_stale_regenerate_is_refused_and_pays_nothing(client, tmp_path, monkeypatch):
    wire = _wire(monkeypatch, tmp_path)
    job_id = _start(client, tmp_path, 20)
    assert _continue(client, job_id, 0, regenerate=1).status_code == 202

    again = _continue(client, job_id, 0, regenerate=1)
    not_made = _continue(client, job_id, 1, regenerate=1)
    not_next = _continue(client, job_id, 0)

    made_again = "That piece was already made again: reload the page"
    assert (again.status_code, again.json()["detail"]) == (409, made_again)
    assert (not_made.status_code, not_made.json()["detail"]) == (409, made_again)
    assert (not_next.status_code, not_next.json()["detail"]) == (
        409,
        "That piece is not the next one: reload the page",
    )
    assert _workflow(job_id).state == JobState.AWAITING_CONTINUE
    assert wire.keys == [job_id, f"{job_id}:100"]


@pytest.mark.slow
def test_retry_now_runs_a_piece_waiting_for_its_automatic_retry_at_once(
    client,
    tmp_path,
    monkeypatch,
):
    wire = _wire(monkeypatch, tmp_path)
    wire.limited_submits = 1 + len(settings.aigen.rate_limit_waits_s)
    job_id = _start(client, tmp_path, 3)
    waiting = _workflow(job_id)
    assert waiting.state == JobState.RETRY_WAIT
    assert waiting.next_retry_at is not None
    assert waiting.next_retry_at > time.time()
    [card] = cards([get_job(job_id)])
    assert card.status == "running"
    assert card.progress == "Piece 1 of 1: Rate limited · retrying automatically"
    assert card.actions == [CardAction(label="Retry now · $0.49", index=0)]
    page = client.get("/clone-long").text
    assert "Piece 1 of 1: Rate limited · retrying automatically" in page
    assert "Retry now · $0.49" in page

    assert _continue(client, job_id, 0, KEY).status_code == 202

    assert _workflow(job_id).state == JobState.SUCCEEDED
    assert get_job(job_id).status == "done"
    assert wire.keys == [job_id]


@pytest.mark.slow
def test_a_run_that_failed_before_its_plan_shows_retry_and_retry_makes_it(
    client,
    tmp_path,
    monkeypatch,
):
    wire = _wire(monkeypatch, tmp_path)
    with monkeypatch.context() as never_queued:
        never_queued.setattr(
            clone_long_service,
            "queue_step",
            lambda job_id, api_key, assets_root: None,
        )
        job_id = _start(client, tmp_path, 3)
    assert SqlWorkflowRepository().claim(_workflow(job_id), 0) is True

    assert reconcile_long_clones() == 0

    failed = _workflow(job_id)
    assert (failed.state, failed.plan) == (JobState.FAILED, None)
    job = get_job(job_id)
    assert (job.status, job.error) == (
        "failed",
        "API key needed: open the card and Retry",
    )
    [card] = cards([job])
    assert card.actions == [CardAction(label="Retry · $0.49", index=0)]

    assert _continue(client, job_id, 0, KEY).status_code == 202

    assert _workflow(job_id).state == JobState.SUCCEEDED
    assert get_job(job_id).status == "done"
    assert wire.keys == [job_id]


@pytest.mark.slow
def test_a_step_that_crashed_before_the_workflow_ran_shows_retry_and_retry_makes_it(
    client,
    tmp_path,
    monkeypatch,
):
    wire = _wire(monkeypatch, tmp_path)

    def disk_gone(keep, repository):
        msg = "disk gone"
        raise OSError(msg)

    with monkeypatch.context() as crashing:
        crashing.setattr(clone_long_handlers, "prune_stale", disk_gone)
        job_id = _start(client, tmp_path, 3)
    job = get_job(job_id)
    assert (job.status, job.error) == ("failed", "disk gone")
    assert _workflow(job_id).state == JobState.PENDING
    [card] = cards([job])
    assert card.actions == [CardAction(label="Retry · $0.49", index=0)]

    assert _continue(client, job_id, 0, KEY).status_code == 202
    again = _continue(client, job_id, 0, KEY)

    assert _workflow(job_id).state == JobState.SUCCEEDED
    assert get_job(job_id).status == "done"
    assert again.status_code == 409
    assert wire.keys == [job_id]


@pytest.mark.slow
def test_an_ffmpeg_join_error_is_retried_by_itself_then_joins_unpaid(
    client,
    tmp_path,
    monkeypatch,
):
    monkeypatch.setenv("OFM_CLONE_LONG_ASSEMBLY_RETRY_INITIAL_S", "0")
    wire = _wire(monkeypatch, tmp_path)
    real_join = VideoTools.join
    joined: list[int] = []

    def join_dies_once(self, parts, dest, shape, work):
        joined.append(len(parts))
        if len(joined) == 1:
            msg = "killed"
            raise RuntimeError(msg)
        return real_join(self, parts, dest, shape, work)

    monkeypatch.setattr(VideoTools, "join", join_dies_once)
    job_id = _start(client, tmp_path, 3)

    waiting = _workflow(job_id)
    assert waiting.state == JobState.RETRY_WAIT
    assert waiting.pieces[0].state == PieceState.SUCCEEDED
    [card] = cards([get_job(job_id)])
    assert card.progress == "Joining the pieces: Failed · retrying automatically"
    assert card.actions == [CardAction(label="Retry now · free", index=1)]

    assert reconcile_long_clones() == 1

    assert _workflow(job_id).state == JobState.SUCCEEDED
    assert get_job(job_id).status == "done"
    assert joined == [1, 1]
    assert wire.keys == [job_id]


@pytest.mark.slow
def test_a_piece_downloaded_without_a_picture_is_downloaded_again_unpaid(
    client,
    tmp_path,
    monkeypatch,
):
    monkeypatch.setenv("OFM_CLONE_LONG_PIECE_RETRY_INITIAL_S", "0")
    wire = _wire(monkeypatch, tmp_path)
    real = wire.generated
    wire.generated = _sound_only(tmp_path / "sound.mp4")
    job_id = _start(client, tmp_path, 3)
    waiting = _workflow(job_id)
    assert waiting.state == JobState.RETRY_WAIT
    assert waiting.pieces[0].provider_task_id == "t1"
    wire.generated = real

    assert reconcile_long_clones() == 1

    assert _workflow(job_id).state == JobState.SUCCEEDED
    assert wire.keys == [job_id]
    assert _size(_joined(job_id)) == (64, 36)


@pytest.mark.slow
@pytest.mark.parametrize(
    ("failure", "sweeps"),
    [(ChaosFailure.TIMEOUT, 1), (ChaosFailure.DOWNLOAD, 0)],
)
def test_a_chaos_run_heals_a_timeout_or_a_broken_download_by_itself(
    admin,
    tmp_path,
    monkeypatch,
    failure,
    sweeps,
):
    monkeypatch.setenv("OFM_CLONE_LONG_PIECE_RETRY_INITIAL_S", "0")
    monkeypatch.setattr(secrets, "choice", lambda failures: failure)
    job_id = _start(admin, tmp_path, 20, data={"provider": "fake_chaos"})

    assert reconcile_long_clones() == sweeps
    assert _workflow(job_id).state == JobState.AWAITING_CONTINUE
    assert _continue(admin, job_id, 1).status_code == 202
    assert reconcile_long_clones() == sweeps

    finished = _workflow(job_id)
    assert finished.state == JobState.SUCCEEDED
    assert get_job(job_id).status == "done"
    attempts: list[int] = []
    for piece in finished.pieces:
        tried = piece.attempts
        attempts.append(tried)
    assert attempts == [1, 1]
    _assert_untinted(_joined(job_id), tmp_path / "long.mp4")
    assert _length(_joined(job_id)) == pytest.approx(20, abs=0.5)


def _assert_untinted(made: Path, source: Path) -> None:
    tools = VideoTools(20)
    colour = tools._mean_rgb(made)
    original = tools._mean_rgb(source)
    assert colour.red == pytest.approx(original.red, abs=6)
    assert colour.green == pytest.approx(original.green, abs=6)
    assert colour.blue == pytest.approx(original.blue, abs=6)


@pytest.mark.slow
def test_a_chaos_piece_refused_by_moderation_stops_and_retry_makes_it(
    admin,
    tmp_path,
    monkeypatch,
):
    monkeypatch.setattr(secrets, "choice", lambda failures: ChaosFailure.MODERATION)
    job_id = _start(admin, tmp_path, 3, data={"provider": "fake_chaos"})

    refused = _workflow(job_id)
    assert refused.state == JobState.REFUSED
    assert refused.pieces[0].state == PieceState.REFUSED
    job = get_job(job_id)
    assert job.status == "failed"
    assert "content moderation" in job.error
    [card] = cards([job])
    assert card.actions == [CardAction(label="Retry · $0.00", index=0)]

    assert _continue(admin, job_id, 0).status_code == 202

    finished = _workflow(job_id)
    assert finished.state == JobState.SUCCEEDED
    assert finished.pieces[0].attempts == 2
    _assert_untinted(_joined(job_id), tmp_path / "long.mp4")


@pytest.mark.slow
def test_a_red_first_piece_made_again_comes_back_green(client, tmp_path):
    job_id = _start(client, tmp_path, 20, data={"provider": "fake_red_first"})
    tools = VideoTools(20)
    red = tools._mean_rgb(_joined(job_id))
    assert red.red > red.green
    [card] = cards([get_job(job_id)])
    assert card.actions == [
        CardAction(label="Continue · $0.00", index=1),
        CardAction(label="Regenerate · $0.00", index=0, regenerate=1),
    ]

    assert _continue(client, job_id, 0, KEY, regenerate=1).status_code == 202

    made_again = _workflow(job_id)
    assert made_again.state == JobState.AWAITING_CONTINUE
    assert made_again.pieces[0].attempts == 2
    green = tools._mean_rgb(_joined(job_id))
    assert green.green > green.red


class _DownLine:
    def __init__(self, name: Any) -> None:
        self.name = name

    def put(self, *args: Any, **kwargs: Any) -> None:
        msg = "the queue is down"
        raise RedisError(msg)


def _queue_down(*args: Any, **kwargs: Any) -> None:
    msg = "the queue is down"
    raise RedisError(msg)


def _crashing() -> TestClient:
    crashing = TestClient(app, raise_server_exceptions=False)
    sign_in(crashing)
    return crashing


def _clone_long_ids() -> list[str]:
    ids: list[str] = []
    for job in list_jobs():
        job_id = job.id
        if job.task == CloneLongTask.RUN:
            ids.append(job_id)
    return ids


def _rate_limited_second_piece(
    client: TestClient,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[Wire, str]:
    monkeypatch.setenv("OFM_CLONE_LONG_PIECE_RETRY_INITIAL_S", "0")
    wire = _wire(monkeypatch, tmp_path)
    job_id = _start(client, tmp_path, 20)
    wire.limited_submits = 1 + len(settings.aigen.rate_limit_waits_s)
    assert _continue(client, job_id, 1).status_code == 202
    assert _workflow(job_id).state == JobState.RETRY_WAIT
    return wire, job_id


def _registered(tmp_path: Path, job_id: str) -> list[Path]:
    found: list[Path] = []
    for path in (tmp_path / "assets").rglob(f"*__clone_long_{job_id}.mp4"):
        stored = path.resolve()
        found.append(stored)
    return found


@pytest.mark.slow
def test_a_first_step_that_cannot_be_queued_fails_the_run_and_the_sweep_leaves_it(
    tmp_path,
    monkeypatch,
):
    wire = _wire(monkeypatch, tmp_path)
    monkeypatch.setattr(clone_long_handlers, "JobQueue", _DownLine)
    crashing = _crashing()

    answer = _post(crashing, _clip(tmp_path / "long.mp4", 3))
    crashing.close()

    assert answer.status_code == 500
    [job_id] = _clone_long_ids()
    job = get_job(job_id)
    assert (job.status, job.error) == ("failed", "Could not start: try again")
    failed = _workflow(job_id)
    assert (failed.state, failed.error_message) == (
        JobState.FAILED,
        "Could not start: try again",
    )
    assert reconcile_long_clones() == 0
    assert wire.keys == []


@pytest.mark.slow
def test_a_regenerate_that_cannot_be_queued_puts_the_run_and_its_piece_back(
    tmp_path,
    monkeypatch,
):
    wire = _wire(monkeypatch, tmp_path)
    crashing = _crashing()
    job_id = _start(crashing, tmp_path, 20)
    paused = _workflow(job_id)
    frame = Workspace(job_id, VideoTools(20)).chain(0)
    frame.write_bytes(b"frame")

    with monkeypatch.context() as queue_down:
        queue_down.setattr(clone_long_service, "queue_step", _queue_down)
        not_queued = _continue(crashing, job_id, 0, regenerate=1)
    with monkeypatch.context() as row_down:
        row_down.setattr(clone_long_service, "reopen_settled", _queue_down)
        not_reopened = _continue(crashing, job_id, 1)

    assert (not_queued.status_code, not_reopened.status_code) == (500, 500)
    put_back = _workflow(job_id)
    assert (put_back.state, put_back.attempts) == (paused.state, paused.attempts)
    assert put_back.pieces == paused.pieces
    assert not frame.exists()
    job = get_job(job_id)
    assert (job.status, job.error) == ("done", None)
    assert wire.keys == [job_id]

    assert _continue(crashing, job_id, 0, regenerate=1).status_code == 202
    crashing.close()

    assert _workflow(job_id).pieces[0].attempts == 2
    assert wire.keys == [job_id, f"{job_id}:100"]


@pytest.mark.slow
def test_a_regenerate_whose_old_frame_cannot_be_dropped_queues_nothing(
    tmp_path,
    monkeypatch,
):
    wire = _wire(monkeypatch, tmp_path)
    crashing = _crashing()
    job_id = _start(crashing, tmp_path, 20)
    paused = _workflow(job_id)
    frame = Workspace(job_id, VideoTools(20)).chain(0)
    frame.mkdir()
    (frame / "held").write_bytes(b"x")

    answer = _continue(crashing, job_id, 0, regenerate=1)
    crashing.close()

    assert answer.status_code == 500
    assert _workflow(job_id).pieces == paused.pieces
    assert wire.keys == [job_id]


@pytest.mark.slow
def test_a_regenerate_whose_queue_fails_after_a_worker_ran_keeps_the_workers_piece(
    tmp_path,
    monkeypatch,
):
    wire = _wire(monkeypatch, tmp_path)
    crashing = _crashing()
    job_id = _start(crashing, tmp_path, 20)
    real_queue_step = clone_long_service.queue_step

    def ran_then_lost(queued_job_id: str, api_key: str, assets_root: str) -> None:
        real_queue_step(queued_job_id, api_key, assets_root)
        _queue_down()

    monkeypatch.setattr(clone_long_service, "queue_step", ran_then_lost)

    answer = _continue(crashing, job_id, 0, regenerate=1)
    crashing.close()

    assert answer.status_code == 409
    made_again = _workflow(job_id)
    assert made_again.state == JobState.AWAITING_CONTINUE
    piece = made_again.pieces[0]
    assert (piece.state, piece.attempts, piece.provider_task_id) == (
        PieceState.SUCCEEDED,
        2,
        "t2",
    )
    assert wire.keys == [job_id, f"{job_id}:100"]


@pytest.mark.slow
def test_a_regenerate_cut_off_after_the_run_reopened_makes_only_that_piece(
    tmp_path,
    monkeypatch,
):
    monkeypatch.setenv("OFM_CLONE_LONG_IDLE_S", "1")
    wire = _wire(monkeypatch, tmp_path)
    crashing = _crashing()
    job_id = _start(crashing, tmp_path, 20)
    real_move = clone_long_service._move

    def moved_then_cut_off(repository, workflow, state):
        real_move(repository, workflow, state)
        msg = "the web process was killed"
        raise RuntimeError(msg)

    with monkeypatch.context() as cut_off:
        cut_off.setattr(clone_long_service, "_move", moved_then_cut_off)
        assert _continue(crashing, job_id, 0, regenerate=1).status_code == 500
    crashing.close()
    time.sleep(1.1)

    assert reconcile_long_clones() == 1

    assert wire.keys == [job_id, f"{job_id}:100"]
    assert _workflow(job_id).state == JobState.AWAITING_CONTINUE


def test_the_fake_providers_are_offered_for_long_clones_outside_production_only(
    monkeypatch,
):
    fakes = {"fake", "fake_red_first", "fake_chaos"}
    assert fakes <= set(long_clone_targets())

    monkeypatch.setenv("OFM_ENV", "production")

    offered = set(long_clone_targets())
    assert "kie" in offered
    assert offered.isdisjoint(fakes)


@pytest.mark.slow
def test_the_sweep_leaves_a_run_whose_step_is_still_in_the_queue(
    client,
    tmp_path,
    monkeypatch,
):
    wire, job_id = _rate_limited_second_piece(client, tmp_path, monkeypatch)

    with monkeypatch.context() as in_line:
        in_line.setattr(clone_long_handlers, "active_job_ids", lambda: {job_id})
        assert reconcile_long_clones() == 0
    assert _workflow(job_id).state == JobState.RETRY_WAIT

    assert reconcile_long_clones() == 1

    assert _workflow(job_id).state == JobState.SUCCEEDED
    assert wire.keys == [job_id, f"{job_id}:1"]


@pytest.mark.slow
def test_a_retryable_error_while_planning_stops_the_run_and_frees_it(
    client,
    tmp_path,
    monkeypatch,
):
    wire = _wire(monkeypatch, tmp_path)
    real_validate = VideoPlanner.validate
    checked: list[str] = []

    def times_out_in_the_worker(self, request):
        checked.append(request.provider)
        if len(checked) == 2:
            msg = "slow"
            raise JobTimeoutException(msg)
        real_validate(self, request)

    monkeypatch.setattr(VideoPlanner, "validate", times_out_in_the_worker)

    job_id = _start(client, tmp_path, 3)

    failed = _workflow(job_id)
    assert (failed.state, failed.plan, failed.lease_token) == (
        JobState.FAILED,
        None,
        None,
    )
    assert get_job(job_id).status == "failed"
    assert reconcile_long_clones() == 0
    assert wire.keys == []


@pytest.mark.slow
def test_a_run_whose_provider_is_no_longer_offered_fails_with_a_sentence(
    client,
    tmp_path,
    monkeypatch,
):
    wire, job_id = _rate_limited_second_piece(client, tmp_path, monkeypatch)
    kept: dict[str, CloneTarget] = {}
    for name, target in long_clone_targets().items():
        offered = target
        if name != "kie":
            kept[name] = offered
    monkeypatch.setattr(
        provider_gateway,
        "_offered_targets",
        lambda production: MappingProxyType(kept),
    )

    assert reconcile_long_clones() == 1

    gone = (
        "This provider is not offered for long clones any more: "
        "Recreate with another one"
    )
    failed = _workflow(job_id)
    assert (failed.state, failed.error_message, failed.lease_token) == (
        JobState.FAILED,
        gone,
        None,
    )
    job = get_job(job_id)
    assert (job.status, job.error) == ("failed", gone)
    [card] = cards([job])
    assert card.actions == []
    assert wire.keys == [job_id]


@pytest.mark.slow
def test_retry_now_clears_the_old_error_of_a_failed_row_and_the_finish_keeps_it_clear(
    client,
    tmp_path,
    monkeypatch,
):
    wire, job_id = _rate_limited_second_piece(client, tmp_path, monkeypatch)
    record_failure(job_id, "'fake_red_first'")
    wire.limited_submits = 1 + len(settings.aigen.rate_limit_waits_s)

    assert _continue(client, job_id, 1, KEY).status_code == 202

    assert _workflow(job_id).state == JobState.RETRY_WAIT
    waiting = get_job(job_id)
    assert (waiting.status, waiting.error) == ("running", None)
    [card] = cards([waiting])
    assert card.status == "running"

    assert _continue(client, job_id, 1, KEY).status_code == 202

    assert _workflow(job_id).state == JobState.SUCCEEDED
    finished = get_job(job_id)
    assert (finished.status, finished.error) == ("done", None)
    assert wire.keys == [job_id, f"{job_id}:1"]


@pytest.mark.slow
def test_a_finished_run_regenerates_its_last_piece_and_registers_a_second_video(
    client,
    tmp_path,
    monkeypatch,
):
    wire = _wire(monkeypatch, tmp_path)
    job_id = _start(client, tmp_path, 20)
    assert _continue(client, job_id, 1).status_code == 202
    assert _workflow(job_id).state == JobState.SUCCEEDED
    assert len(_registered(tmp_path, job_id)) == 1
    [card] = cards([get_job(job_id)])
    assert card.actions == [
        CardAction(label="Regenerate · $0.98", index=1, regenerate=1),
    ]
    wire.generated = _clip(tmp_path / "longer.mp4", 3)

    assert _continue(client, job_id, 1, regenerate=1).status_code == 202

    made_again = _workflow(job_id)
    assert made_again.state == JobState.SUCCEEDED
    assert (made_again.pieces[1].attempts, made_again.pieces[1].provider_task_id) == (
        2,
        "t3",
    )
    assert made_again.assembled_pieces == 2
    assert wire.keys == [job_id, f"{job_id}:1", f"{job_id}:101"]
    assert _length(_joined(job_id)) == pytest.approx(5, abs=0.3)
    assert len(_registered(tmp_path, job_id)) == 2
    job = get_job(job_id)
    assert (job.status, job.error) == ("done", None)
    [card] = cards([job])
    assert card.actions == [
        CardAction(label="Regenerate · $0.98", index=1, regenerate=2),
    ]


@pytest.mark.slow
def test_a_finished_run_whose_pieces_were_pruned_offers_no_regenerate(
    client,
    tmp_path,
    monkeypatch,
):
    wire = _wire(monkeypatch, tmp_path)
    job_id = _start(client, tmp_path, 3)
    [card] = cards([get_job(job_id)])
    assert card.actions == [
        CardAction(label="Regenerate · $0.49", index=0, regenerate=1),
    ]
    old = time.time() - 15 * 24 * 3600
    os.utime(work_root() / job_id, (old, old))
    _start(client, tmp_path, 3)

    assert not (work_root() / job_id).exists()
    [card] = cards([get_job(job_id)])
    assert card.actions == []
    again = _continue(client, job_id, 0, regenerate=1)
    assert (again.status_code, again.json()["detail"]) == (
        400,
        "The pieces were cleared: start again",
    )
    assert len(wire.keys) == 2


def _served_length(client: TestClient, job_id: str, tmp_path: Path) -> float:
    served = client.get(f"/clone-long/files/{job_id}/0?dl=1")
    assert served.status_code == 200
    copy = tmp_path / f"served_{secrets.token_hex(4)}.mp4"
    copy.write_bytes(served.content)
    return _length(copy)


@pytest.mark.slow
def test_a_run_refused_on_its_last_piece_shows_and_serves_the_video_joined_so_far(
    client,
    tmp_path,
    monkeypatch,
):
    wire = _wire(monkeypatch, tmp_path)
    wire.answers["t3"] = TaskState(state="failed", error="flagged as sensitive")
    job_id = _start(client, tmp_path, 32)
    assert _continue(client, job_id, 1).status_code == 202
    assert _continue(client, job_id, 2).status_code == 202
    assert _workflow(job_id).state == JobState.REFUSED
    assert get_job(job_id).status == "failed"

    card = client.get(f"/clone-long/cards/{job_id}")
    refused = card.text

    assert card.headers["cache-control"] == "no-store"
    assert "Piece 3 of 3 refused · 2 kept" in refused
    assert f'<video src="/clone-long/files/{job_id}/0' in refused
    assert f'href="/clone-long/files/{job_id}/0?dl=1&amp;v=' in refused
    assert "download-btn" in refused
    assert "Retry · $" in refused
    assert _served_length(client, job_id, tmp_path) == pytest.approx(4, abs=0.3)

    running = _workflow(job_id)
    assert reopen_settled(job_id) is True
    SqlWorkflowRepository().transition(running, JobState.GENERATING)

    generating = client.get(f"/clone-long/cards/{job_id}").text

    assert "data-pending" in generating
    assert "Generating piece 3 of 3…" in generating
    assert f'<video src="/clone-long/files/{job_id}/0' in generating
    assert _served_length(client, job_id, tmp_path) == pytest.approx(4, abs=0.3)
