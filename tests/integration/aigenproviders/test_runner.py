# Copyright (C) 2026 jpkrajewski

from decimal import Decimal
from typing import override

import pytest
from signin import make_user

from ofmhelpers.db.jobs.store import create_job, get_job
from ofmhelpers.features.jobs.runner import run_job
from ofmhelpers.integrations.ai_providers import runner, self_heal, tasks
from ofmhelpers.integrations.ai_providers.base import TaskState
from ofmhelpers.integrations.ai_providers.catalog import get_spec
from ofmhelpers.integrations.ai_providers.errors import (
    ProviderAuthError,
    ProviderGenerationError,
    ProviderNoCreditsError,
    ProviderRateLimitError,
    ProviderTimeoutError,
    ProviderUnavailableError,
)

SPEC = get_spec("kie:wan/3-0-video")


class ScriptedProvider:
    name = "kie"
    label = "Scripted"
    idempotent_submit = False

    def __init__(self, states, submit_errors=(), download_errors=()):
        self.api_key = "key"
        self.states = list(states)
        self.submit_errors = list(submit_errors)
        self.download_errors = list(download_errors)
        self.submitted = []
        self.downloaded = []

    def submit(self, spec, payload, idempotency_key):
        self.submitted.append((spec.key, payload, idempotency_key))
        if self.submit_errors:
            raise self.submit_errors.pop(0)
        return f"task-{len(self.submitted)}"

    def callback_url(self, job_key):
        del job_key
        return ""

    def send_lighter(self):
        self.lighter_from = len(self.submitted) + 1
        return True

    def min_poll_interval_s(self):
        return 0

    def status(self, task_id):
        del task_id
        state = self.states.pop(0)
        if isinstance(state, Exception):
            raise state
        return state

    def download(self, url, dest):
        self.downloaded.append(url)
        if self.download_errors:
            raise self.download_errors.pop(0)
        dest.write_bytes(b"result")
        return dest


DONE = TaskState(state="done", urls=["https://cdn/x/out.mp4"])
PENDING = TaskState(state="pending")


@pytest.fixture(autouse=True)
def _fast(monkeypatch, tmp_path):
    monkeypatch.setenv("OFM_AIGEN_OUT_DIR", str(tmp_path))
    monkeypatch.setenv("OFM_AIGEN_POLL_INTERVAL_S", "0")
    monkeypatch.setattr(runner.time, "sleep", lambda _s: None)


@pytest.fixture(autouse=True)
def slept(monkeypatch) -> list[float]:
    monkeypatch.setenv("OFM_AIGEN_RATE_LIMIT_WAITS_S", "[10, 30, 60]")
    monkeypatch.setenv("OFM_AIGEN_RATE_LIMIT_MAX_WAIT_S", "180")
    monkeypatch.setenv("OFM_AIGEN_DOWNLOAD_RETRY_WAITS_S", "[5, 15]")
    waits: list[float] = []
    monkeypatch.setattr(self_heal, "_sleep", waits.append)
    return waits


class SeenUrls(runner.ResultSink):
    def __init__(self) -> None:
        self.seen: list[str] = []

    @override
    def urls(self, urls: list[str]) -> None:
        self.seen.extend(urls)


def test_submits_once_waits_and_saves_the_result(tmp_path):
    provider = ScriptedProvider([PENDING, PENDING, DONE])
    sink = SeenUrls()

    [path] = runner.generate(
        provider,
        SPEC,
        {"prompt": "p"},
        "job1",
        runner.GenerationRun(sink=sink),
    )

    assert provider.submitted == [(SPEC.key, {"prompt": "p"}, "job1")]
    assert sink.seen == ["https://cdn/x/out.mp4"]
    assert path == tmp_path / "kie_task-1.mp4"
    assert path.read_bytes() == b"result"
    assert tasks.recall("job1") is not None, "forgotten once its job is saved"


def test_a_rerun_resumes_the_remembered_request_instead_of_paying_again():
    tasks.remember(
        tasks.ProviderTask(
            job_id="job2",
            provider="kie",
            model=SPEC.key,
            task_id="old",
            api_key="k",
        ),
    )
    provider = ScriptedProvider([DONE])

    runner.generate(provider, SPEC, {"prompt": "p"}, "job2")

    assert provider.submitted == []


def test_a_transient_status_error_is_retried():
    provider = ScriptedProvider([ProviderUnavailableError("blip"), DONE])

    assert runner.generate(provider, SPEC, {}, "job3")


def test_a_fatal_status_error_is_raised():
    provider = ScriptedProvider([ProviderAuthError("Fake", "bad key")])

    with pytest.raises(ProviderAuthError):
        runner.generate(provider, SPEC, {}, "job4")


def test_a_failed_generation_fails_with_the_providers_reason_and_is_forgotten():
    provider = ScriptedProvider([TaskState(state="failed", error="nsfw input")])

    with pytest.raises(ProviderGenerationError, match="nsfw input"):
        runner.generate(provider, SPEC, {}, "job5")
    assert tasks.recall("job5") is None


UNFETCHED = TaskState(
    state="failed",
    error="Scripted: Chinese server is slow",
    unfetched=True,
)


def test_a_request_whose_reference_was_not_fetched_is_sent_again(monkeypatch):
    monkeypatch.setenv("OFM_AIGEN_UNFETCHED_RETRY_WAITS_S", "[20, 60, 120]")
    waits: list[float] = []
    monkeypatch.setattr(runner.time, "sleep", waits.append)
    provider = ScriptedProvider([UNFETCHED, UNFETCHED, DONE])

    [path] = runner.generate(provider, SPEC, {"prompt": "p"}, "job5c")

    assert path.read_bytes() == b"result"
    assert len(provider.submitted) == 3
    assert [w for w in waits if w] == [20, 60]
    assert tasks.recall("job5c").task_id == "task-3"


def test_a_reference_never_fetched_fails_after_its_tries_saying_so(monkeypatch):
    monkeypatch.setenv("OFM_AIGEN_UNFETCHED_RETRY_WAITS_S", "[20, 60, 120]")
    provider = ScriptedProvider([UNFETCHED] * 4)

    with pytest.raises(ProviderGenerationError) as failed:
        runner.generate(provider, SPEC, {}, "job5d")

    assert str(failed.value) == (
        "Scripted: Chinese server is slow. Tried 4 times, nothing was charged"
    )
    assert len(provider.submitted) == 4
    assert provider.lighter_from == 4
    assert tasks.recall("job5d") is None


def test_a_resend_leaves_the_jobs_other_parts_remembered(monkeypatch):
    monkeypatch.setenv("OFM_AIGEN_UNFETCHED_RETRY_WAITS_S", "[0]")
    tasks.remember(
        tasks.ProviderTask(
            job_id="job5e",
            provider="kie",
            model=SPEC.key,
            task_id="paid",
            api_key="k",
        ),
    )
    provider = ScriptedProvider([UNFETCHED, DONE])

    runner.generate(provider, SPEC, {}, "job5e", runner.GenerationRun(part=1))

    assert tasks.recall("job5e").task_id == "paid"


def test_any_other_failure_is_never_sent_again():
    provider = ScriptedProvider([TaskState(state="failed", error="nsfw input")])

    with pytest.raises(ProviderGenerationError):
        runner.generate(provider, SPEC, {}, "job5f")
    assert len(provider.submitted) == 1


def test_a_generation_ended_for_want_of_credits_is_no_credits():
    provider = ScriptedProvider(
        [TaskState(state="failed", error="balance too low", no_credits=True)],
    )

    with pytest.raises(ProviderNoCreditsError, match="balance too low"):
        runner.generate(provider, SPEC, {}, "job5b")
    assert tasks.recall("job5b") is None


def test_a_timeout_keeps_the_request_for_recovery(monkeypatch):
    monkeypatch.setenv("OFM_AIGEN_VIDEO_POLL_TIMEOUT_S", "0")
    provider = ScriptedProvider([])

    with pytest.raises(ProviderTimeoutError, match="recovery finishes"):
        runner.generate(provider, SPEC, {}, "job6")
    task = tasks.recall("job6")
    assert task is not None
    assert (task.provider, task.task_id, task.api_key) == ("kie", "task-1", "key")


def test_several_results_are_saved_side_by_side(tmp_path):
    urls = ["https://cdn/a.png", "https://cdn/b.png?sig=1"]
    provider = ScriptedProvider([TaskState(state="done", urls=urls)])

    paths = runner.generate(provider, get_spec("kie:nano-banana-pro"), {}, "job7")

    assert [p.name for p in paths] == ["kie_task-1_0.png", "kie_task-1_1.png"]


def test_a_rate_limited_submit_waits_the_providers_hint_and_goes_again(slept):
    provider = ScriptedProvider(
        [DONE],
        submit_errors=[ProviderRateLimitError("slow down", retry_after_s=42)],
    )

    runner.generate(provider, SPEC, {}, "job8")

    assert len(provider.submitted) == 2
    assert {key for *_, key in provider.submitted} == {"job8"}
    assert slept == [42]
    task = tasks.recall("job8")
    assert task is not None
    assert task.task_id == "task-2"


def test_a_rate_limit_hint_past_the_budget_fails_at_once(slept):
    provider = ScriptedProvider(
        [],
        submit_errors=[ProviderRateLimitError("slow down", retry_after_s=3600)],
    )

    with pytest.raises(ProviderRateLimitError):
        runner.generate(provider, SPEC, {}, "job9")

    assert len(provider.submitted) == 1
    assert slept == []
    assert tasks.recall("job9") is None


def test_the_budget_caps_all_waits_together(slept, monkeypatch):
    monkeypatch.setenv("OFM_AIGEN_RATE_LIMIT_MAX_WAIT_S", "50")
    limited = [ProviderRateLimitError("slow", retry_after_s=20) for _ in range(4)]
    provider = ScriptedProvider([], submit_errors=limited)

    with pytest.raises(ProviderRateLimitError):
        runner.generate(provider, SPEC, {}, "job10")

    assert slept == [20, 20], "a third 20 s wait would pass 50 s"
    assert len(provider.submitted) == 3


@pytest.mark.parametrize(
    "error",
    [ProviderUnavailableError("5xx or read timeout"), ProviderAuthError("Fake", "")],
    ids=["unavailable", "auth"],
)
def test_any_other_submit_failure_is_never_resent(slept, error):
    provider = ScriptedProvider([], submit_errors=[error])

    with pytest.raises(type(error)):
        runner.generate(provider, SPEC, {}, "job11")

    assert len(provider.submitted) == 1
    assert slept == []


def test_a_failed_download_is_tried_again(slept):
    provider = ScriptedProvider(
        [DONE],
        download_errors=[ProviderUnavailableError("connection reset")],
    )

    [path] = runner.generate(provider, SPEC, {}, "job12")

    assert path.read_bytes() == b"result"
    assert provider.downloaded == ["https://cdn/x/out.mp4"] * 2
    assert slept == [5]
    assert len(provider.submitted) == 1


def test_a_download_failing_every_try_keeps_the_request(slept):
    failing = [ProviderUnavailableError("cdn down") for _ in range(3)]
    provider = ScriptedProvider([DONE], download_errors=failing)

    with pytest.raises(ProviderUnavailableError, match="cdn down"):
        runner.generate(provider, SPEC, {}, "job13")

    assert len(provider.downloaded) == 3
    assert slept == [5, 15]
    assert tasks.recall("job13") is not None, "a re-run downloads, never pays"


def test_a_download_failing_for_another_reason_is_not_retried(slept):
    provider = ScriptedProvider([DONE], download_errors=[OSError("No space left")])

    with pytest.raises(OSError, match="No space left"):
        runner.generate(provider, SPEC, {}, "job14")

    assert len(provider.downloaded) == 1
    assert slept == []


def test_a_jobs_requests_and_their_cost_are_kept_in_its_row_never_the_key():
    job_id = create_job("ai", {"prompt": "p"}, actor=str(make_user().id))
    first = ScriptedProvider(
        [TaskState(state="done", urls=["https://cdn/x/a.mp4"], cost_usd=0.4)],
    )
    second = ScriptedProvider(
        [TaskState(state="done", urls=["https://cdn/x/b.mp4"], cost_usd=0.25)],
    )

    def run() -> list[str]:
        made = runner.generate(first, SPEC, {"prompt": "p"}, job_id)
        made += runner.generate(
            second,
            SPEC,
            {"prompt": "p"},
            job_id,
            runner.GenerationRun(part=1),
        )
        return [str(path) for path in made]

    run_job(job_id, run, {})

    job = get_job(job_id)
    assert job is not None
    assert job.params == {"prompt": "p"}
    assert (job.cost_usd, job.cost_estimated) == (Decimal("0.65"), False)
    assert [
        (g.part, g.provider, g.model, g.task_id, g.state, g.cost_usd)
        for g in job.meta.generations
    ] == [
        (0, "kie", SPEC.key, "task-1", "done", 0.4),
        (1, "kie", SPEC.key, "task-1", "done", 0.25),
    ]
    assert all(g.seconds is not None for g in job.meta.generations)
    assert '"key"' not in job.meta.model_dump_json()
    assert "api_key" not in job.meta.model_dump_json()
    assert [g.key_tail for g in job.meta.generations] == [None, None]
    assert tasks.of_job(job_id) == []


def test_a_job_that_asked_no_provider_keeps_an_empty_meta():
    job_id = create_job("download_media", {"urls": ["u"]}, actor=str(make_user().id))

    run_job(job_id, list, {})

    job = get_job(job_id)
    assert job is not None
    assert (job.meta.generations, job.cost_usd) == ([], None)
