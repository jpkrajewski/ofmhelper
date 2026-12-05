# Copyright (C) 2026 jpkrajewski

from enum import StrEnum

from pydantic import BaseModel, Field, JsonValue


class TaskStatus(StrEnum):
    PENDING = "pending"
    DONE = "done"
    FAILED = "failed"


class JobStatus(StrEnum):
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"


class JobPreview(BaseModel):
    remote_url: str
    kind: str | None = None


class GenerationRecord(BaseModel):
    part: int = 0
    provider: str
    model: str
    task_id: str
    state: TaskStatus | None = None
    cost_usd: float | None = None
    seconds: float | None = None
    key_tail: str | None = None


class JobMeta(BaseModel):
    generations: list[GenerationRecord] = Field(default_factory=list)
    executions: list[JsonValue] = Field(default_factory=list)
