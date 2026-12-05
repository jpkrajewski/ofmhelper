# Copyright (C) 2026 jpkrajewski

from datetime import date
from enum import StrEnum

from pydantic import BaseModel


class PostKind(StrEnum):
    IMAGE = "image"
    VIDEO = "video"


class PostSource(StrEnum):
    POSTED = "posted"
    THREADS = "threads"


class PostStatus(StrEnum):
    QUEUED = "queued"
    PUBLISHING = "publishing"
    PUBLISHED = "published"
    FAILED = "failed"


class ModelLink(BaseModel):
    preset: str
    link_id: int
    url: str


class Channel(BaseModel):
    id: int
    user_id: int
    platform: str
    account_name: str
    paused: bool = False
    error: str | None = None
    next_at: float | None = None
    resume_at: float | None = None
    cookies_expire_at: float | None = None


class Failing(BaseModel):
    channel_id: int
    error: str


class NewPost(BaseModel):
    file_id: str
    name: str
    kind: PostKind
    source: PostSource
    preset: str


class Post(NewPost):
    id: int
    channel_id: int
    status: PostStatus
    attempts: int = 0
    job_id: str | None = None
    remote_id: str | None = None
    title: str | None = None
    description: str | None = None
    link: str | None = None
    error: str | None = None
    created_at: float
    started_at: float | None = None
    published_at: float | None = None


class PostCounts(BaseModel):
    queued: int = 0
    publishing: int = 0
    published: int = 0
    failed: int = 0
    today: int = 0


class PinDay(BaseModel):
    channel_id: int
    preset: str
    day: date
    published: int = 0
    ig: int = 0
    failed: int = 0
