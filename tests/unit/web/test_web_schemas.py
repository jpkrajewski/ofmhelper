# Copyright (C) 2026 jpkrajewski

import time

import pytest
from pydantic import ValidationError

from ofmhelpers.db.documents.jobs import JobStatus
from ofmhelpers.db.jobs.schema import Job


def _job_dict(**overrides):
    base = {
        "id": "9a0c51ed",
        "task": "fake_ai",
        "params": {"prompt": "hi"},
        "actor": "admin",
        "status": "running",
        "result": None,
        "error": None,
        "created_at": time.time(),
    }
    base.update(overrides)
    return base


def test_job_validates_a_current_running_record():
    job = Job.model_validate(_job_dict())
    assert job.id == "9a0c51ed"
    assert job.status is JobStatus.RUNNING
    assert job.result is None


@pytest.mark.parametrize(
    "result",
    [
        [{"name": "a.mp4", "path": "/app/kieai_out/a.mp4"}],
        [{"url": "u", "success": True, "output_paths": ["/x"]}],
        "1AbCdriveFileId",
        None,
    ],
)
def test_job_accepts_every_result_shape_used_today(result):
    job = Job.model_validate(_job_dict(status="done", result=result))
    assert job.result == result


def test_job_preserves_optional_preview_payload():
    job = Job.model_validate(_job_dict(preview={"remote_url": "https://x/y.mp4"}))
    assert job.preview.remote_url == "https://x/y.mp4"


def test_job_rejects_unknown_status_enum():
    with pytest.raises(ValidationError):
        Job.model_validate(_job_dict(status="queued"))


def test_job_rejects_missing_required_field():
    bad = _job_dict()
    del bad["created_at"]
    with pytest.raises(ValidationError):
        Job.model_validate(bad)


def test_job_rejects_wrong_type_for_created_at():
    with pytest.raises(ValidationError):
        Job.model_validate(_job_dict(created_at="not-a-number"))
