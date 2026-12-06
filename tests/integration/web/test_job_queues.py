# Copyright (C) 2026 jpkrajewski

import json
import threading
lazy from collections.abc import Iterator

import logfire
import pytest
import worker_tasks
from logfire.testing import CaptureLogfire, TestExporter
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from rq import SimpleWorker, Worker

from ofmhelpers.background.worker import ConfiguredWorker
from ofmhelpers.cache import (
    JOB_QUEUES,
    JobQueue,
    Line,
    QueueName,
    active_job_ids,
    get_queue,
    get_redis,
)
from ofmhelpers.config import settings
from ofmhelpers.config.settings import QueuePriority
from ofmhelpers.db.jobs.store import create_job
from ofmhelpers.features.jobs.runner import run_job
from ofmhelpers.monitoring import telemetry


@pytest.fixture(autouse=True)
def _async_broker(monkeypatch):
    monkeypatch.setenv("OFM_RQ_ASYNC", "true")
    get_redis().flushdb()
    yield
    get_redis().flushdb()


class _InlineWorker(SimpleWorker, ConfiguredWorker):
    def work(self, *args, **kwargs):
        return Worker.work(self, *args, **kwargs)


def _drain_media() -> None:
    _InlineWorker([get_queue(QueueName.MEDIA)], connection=get_redis()).work(burst=True)


def _waiting_job() -> str:
    return create_job("seedance", {})


def test_jobs_run_in_the_order_they_joined():
    media = JobQueue(name=QueueName.MEDIA)
    for name in ("first", "second", "third"):
        media.put(worker_tasks.note_down, (name,))

    _drain_media()

    assert get_redis().lrange("ran", 0, -1) == [b"first", b"second", b"third"]


def test_a_job_someone_waits_for_joins_the_front_of_the_line():
    media = JobQueue(name=QueueName.MEDIA)
    media.put(worker_tasks.note_down, ("first",))
    media.put(worker_tasks.note_down, ("second",))
    media.put(worker_tasks.note_down, ("watched",), at_front=True)

    _drain_media()

    assert get_redis().lrange("ran", 0, -1) == [b"watched", b"first", b"second"]


def test_a_waiting_job_dropped_never_runs_and_leaves_nothing_in_redis():
    media = JobQueue(name=QueueName.MEDIA)
    dropped = _waiting_job()
    rq_job = media.put(worker_tasks.note_down, (dropped,))
    media.put(worker_tasks.note_down, ("kept",))

    assert media.drop(dropped) is True
    assert media.drop(dropped) is False
    _drain_media()

    assert get_redis().lrange("ran", 0, -1) == [b"kept"]
    assert not get_redis().exists(rq_job.key)


def test_the_line_says_how_many_are_ahead_of_each_job():
    media = JobQueue(name=QueueName.MEDIA)
    first, second = _waiting_job(), _waiting_job()
    media.put(run_job, (first, worker_tasks.make_result, {"name": "a.mp4"}))
    media.put(run_job, (second, worker_tasks.make_result, {"name": "b.mp4"}))

    line = media.line()
    assert (line.ahead(first), line.ahead(second)) == (0, 1)


def test_a_line_counts_the_running_jobs_and_knows_who_does_not_wait():
    line = Line(running=2, waiting=["a", "b"])

    assert (line.ahead("a"), line.ahead("b")) == (2, 3)
    assert line.ahead("gone") is None
    assert "a" in line
    assert "gone" not in line


def test_the_job_being_run_counts_as_ahead():
    media = JobQueue(name=QueueName.MEDIA)
    waiting = _waiting_job()
    media.put(worker_tasks.note_the_line)
    media.put(run_job, (waiting, worker_tasks.make_result, {"name": "a.mp4"}))

    _drain_media()

    seen = Line.model_validate_json(get_redis().get("line_seen"))
    assert seen.waiting == [waiting]
    assert seen.ahead(waiting) == 1


def test_a_job_waiting_on_the_media_queue_is_not_taken_for_cut_off():
    job_id = _waiting_job()
    JobQueue(name=QueueName.MEDIA).put(
        run_job,
        (job_id, worker_tasks.make_result, {"name": "a.mp4"}),
    )

    assert job_id in active_job_ids()


def test_default_is_on_top_and_media_at_the_bottom_one_at_a_time():
    queues = settings.infra.queues
    assert list(queues) == list(QueueName)
    priorities = [queue.priority for queue in list(queues.values())]
    assert priorities == sorted(priorities)
    assert queues[QueueName.DEFAULT].priority == QueuePriority.HIGHEST
    assert queues[QueueName.MEDIA].priority == QueuePriority.LOWEST
    assert queues[QueueName.MEDIA].workers == 1
    assert QueueName.MEDIA in JOB_QUEUES


def test_a_cut_someone_waits_for_gets_the_cpu_before_exports_and_trials():
    queues = settings.infra.queues
    assert queues[QueueName.EDIT].priority == QueuePriority.HIGHEST
    assert queues[QueueName.EDIT].workers == 1
    assert queues[QueueName.EDIT].priority < queues[QueueName.MEDIA].priority


def test_joining_a_line_is_logged_without_the_jobs_arguments(capfire: CaptureLogfire):
    media = JobQueue(name=QueueName.MEDIA)
    media.put(worker_tasks.note_down, ("before",))
    job_id = _waiting_job()

    media.put(
        run_job,
        (job_id, worker_tasks.make_result, {"name": "a", "key": "sk-secret"}),
    )

    spans = capfire.exporter.exported_spans_as_dict()
    logged = [s["attributes"] for s in spans if s["name"].startswith("queue {queue}")]
    assert [(a["queue"], a["func"], a["ahead"]) for a in logged] == [
        ("media", "note_down", 0),
        ("media", "run_job", 1),
    ]
    assert logged[1]["rq_job_id"]
    assert "sk-secret" not in json.dumps(spans, default=str)


def test_a_run_says_its_queue_how_long_it_waited_and_who_still_waits(
    capfire: CaptureLogfire,
):
    media = JobQueue(name=QueueName.MEDIA)
    first = media.put(worker_tasks.note_down, ("first",))
    second = media.put(worker_tasks.note_down, ("second",))

    _drain_media()

    runs = [
        s["attributes"]
        for s in capfire.exporter.exported_spans_as_dict()
        if s["name"] == "rq {func}"
    ]
    assert [(r["queue"], r["waiting"]) for r in runs] == [("media", 1), ("media", 0)]
    assert [r["rq_job_id"] for r in runs] == [first.id, second.id]
    assert all(r["waited_s"] >= 0 for r in runs)
    assert all("note_down" in r["func"] for r in runs)
    chosen = {name for name in runs[0] if not name.startswith(("logfire.", "code."))}
    assert chosen == {"func", "rq_job_id", "queue", "waited_s", "waiting"}


@pytest.fixture
def production_processors(monkeypatch: pytest.MonkeyPatch) -> Iterator[TestExporter]:
    configure = logfire.configure
    seen: dict[str, object] = {}
    monkeypatch.setattr(telemetry.logfire, "configure", lambda **kw: seen.update(kw))
    for name in ("instrument_sqlalchemy", "instrument_requests", "instrument_httpx"):
        monkeypatch.setattr(telemetry.logfire, name, lambda: None)
    monkeypatch.setattr(telemetry, "_configured", threading.Event())
    telemetry.configure_telemetry("ascend-test")
    exporter = TestExporter()
    production = seen["additional_span_processors"]
    assert isinstance(production, list)
    configure(
        send_to_logfire=False,
        console=False,
        additional_span_processors=[*production, SimpleSpanProcessor(exporter)],
    )
    yield exporter
    configure(send_to_logfire=False, console=False)


def test_a_secret_in_a_jobs_arguments_never_reaches_its_run_span(
    production_processors: TestExporter,
):
    exporter = production_processors
    secret = "sk-" + "a1" * 20
    JobQueue(name=QueueName.MEDIA).put(worker_tasks.note_down, (secret,))

    _drain_media()

    spans = exporter.exported_spans_as_dict()
    [run] = [s["attributes"] for s in spans if s["name"] == "rq {func}"]
    assert "note_down" in run["func"]
    assert secret not in json.dumps(spans, default=str)
