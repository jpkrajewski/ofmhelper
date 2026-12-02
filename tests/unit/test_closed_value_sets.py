# Copyright (C) 2026 jpkrajewski

from datetime import UTC, datetime

import pytest

from ofmhelpers.config.settings import Environment, InfraSettings
from ofmhelpers.db.clone_ai_checks.schema import ErrorKind
from ofmhelpers.db.documents.clone_ai_checks import Glitch, GlitchSeverity
from ofmhelpers.db.documents.jobs import JobMeta, TaskStatus
from ofmhelpers.db.jobs.schema import JobStatus
from ofmhelpers.db.short_links.schema import LinkHitKind, LinkStatus, SelfClick
from ofmhelpers.features.clone_links.constants import HaltKind
from ofmhelpers.features.downloads.cleanup import Rule
from ofmhelpers.features.edit.options import PreparedKind
from ofmhelpers.features.edit.service import CutState, Prepared
from ofmhelpers.features.notifications.schema import Notification, NotificationKind
from ofmhelpers.integrations.ai_providers.base import TaskState
from ofmhelpers.integrations.ai_providers.higgsfield.models import (
    HiggsfieldRequest,
    HiggsfieldStatus,
)
from ofmhelpers.integrations.ai_providers.schema import (
    MediaKind,
    ModelChoice,
    OutputKind,
    PromptUse,
    ScalarType,
)
from ofmhelpers.integrations.ai_providers.tasks import ProviderTask
from ofmhelpers.media.repurpose.devices import CreationTime, Tags

STORED_TASK = (
    '{"job_id": "job-1", "part": 0, "provider": "kie", "model": "m",'
    ' "task_id": "t-1", "api_key": "k", "created_at": 1.0, "state": "done",'
    ' "cost_usd": 0.5, "seconds": 3.0}'
)


def test_a_provider_task_kept_in_redis_reads_its_state_back_as_the_enum() -> None:
    task = ProviderTask.model_validate_json(STORED_TASK)

    assert task.state is TaskStatus.DONE
    assert '"state":"done"' in task.model_dump_json()


def test_a_generation_kept_in_the_job_meta_reads_its_state_back_as_the_enum() -> None:
    meta = JobMeta.model_validate(
        {
            "generations": [
                {"provider": "kie", "model": "m", "task_id": "t-1", "state": "failed"},
            ],
        },
    )

    assert meta.generations[0].state is TaskStatus.FAILED
    assert meta.model_dump(mode="json")["generations"][0]["state"] == "failed"


def test_a_provider_status_validates_from_its_string() -> None:
    state = TaskState.model_validate({"state": "pending"})

    assert state.state is TaskStatus.PENDING
    assert state.urls == []


def test_the_edit_page_states_are_the_job_statuses() -> None:
    assert Prepared.model_validate({"status": "done"}).status is JobStatus.DONE
    assert CutState.model_validate({"status": "failed"}).status is JobStatus.FAILED
    assert Prepared(status=JobStatus.RUNNING).model_dump(mode="json")["status"] == (
        "running"
    )


def test_a_glitch_severity_validates_from_the_llm_answer() -> None:
    glitch = Glitch.model_validate({"at_s": 1.0, "what": "x", "severity": "blocking"})

    assert glitch.severity is GlitchSeverity.BLOCKING
    assert Glitch.model_json_schema()["$defs"]["GlitchSeverity"]["enum"] == [
        "minor",
        "blocking",
    ]


def test_a_self_link_hit_kind_validates_from_its_string() -> None:
    click = SelfClick.model_validate({"link_id": 1, "kind": "click"})

    assert click.kind is LinkHitKind.CLICK
    assert click.model_dump(mode="json")["kind"] == "click"


def test_a_notification_kind_dumps_as_its_string() -> None:
    note = Notification(
        id="n",
        event_ids=[],
        title="t",
        text="x",
        url="/",
        at=datetime(2026, 12, 1, tzinfo=UTC),
    )

    assert note.kind is NotificationKind.INFO
    assert f"{note.kind}" == "info"
    assert note.model_dump(mode="json")["kind"] == "info"


def test_a_model_choice_dumps_its_kind_and_prompt_as_strings() -> None:
    choice = ModelChoice.model_validate(
        {
            "key": "kie:m",
            "provider": "kie",
            "label": "M",
            "family": "f",
            "kind": "video",
            "prompt": "none",
        },
    )

    assert (choice.kind, choice.prompt) == (OutputKind.VIDEO, PromptUse.NONE)
    assert choice.model_dump(mode="json")["prompt"] == "none"


def test_device_tags_read_creation_time_from_the_device_json() -> None:
    assert Tags.model_validate({"creation_time": "recent"}).creation_time is (
        CreationTime.RECENT
    )


def test_a_higgsfield_answer_reads_its_status_as_the_enum() -> None:
    answer = HiggsfieldRequest.model_validate({"status": "nsfw"})

    assert answer.status is HiggsfieldStatus.NSFW
    assert answer.failure == "rejected by content moderation"


def test_the_environment_validates_from_ofm_env(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("OFM_ENV", "production")

    assert InfraSettings(_env_file=None).environment is Environment.PRODUCTION


@pytest.mark.parametrize(
    ("enum_value", "raw"),
    [
        (ErrorKind.QUOTA, "quota"),
        (LinkStatus.DELETING, "deleting"),
        (HaltKind.NO_CREDITS, "no_credits"),
        (Rule.UNUSED, "unused"),
        (PreparedKind.FRAMES, "frames"),
        (MediaKind.AUDIO, "audio"),
        (ScalarType.BOOLEAN, "boolean"),
    ],
)
def test_each_closed_set_member_is_its_stored_string(
    enum_value: str,
    raw: str,
) -> None:
    assert enum_value == raw
    assert f"{enum_value}" == raw
