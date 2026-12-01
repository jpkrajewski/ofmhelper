# Copyright (C) 2026 jpkrajewski

from enum import StrEnum

from pydantic import BaseModel, Field


class ErrorKind(StrEnum):
    QUOTA = "quota"
    SETUP = "setup"
    FAILED = "failed"


class GlitchSeverity(StrEnum):
    MINOR = "minor"
    BLOCKING = "blocking"


class Verdict(StrEnum):
    GOOD = "GOOD"
    GLITCHY = "GLITCHY"


class Glitch(BaseModel):
    at_s: float = Field(
        description="When it shows: the time label of the still, in seconds.",
    )
    what: str = Field(description="What is wrong, a few words, e.g. 'no belly button'.")
    severity: GlitchSeverity = Field(
        description="blocking: stops the reel from being posted; minor: noticeable"
        " but postable.",
    )


class CloneAiCheck(BaseModel):
    video: str
    video_seconds: float | None = None
    stills_at: list[float] = Field(default_factory=list)
    frame_px: int
    verdict: Verdict | None = None
    glitch_percent: int | None = None
    glitches: list[Glitch] = Field(default_factory=list)
    reasoning: str = ""
    provider: str = ""
    model: str = ""
    prompt_system: str
    prompt_text: str
    raw_answer: str = ""
    attempts: int = 0
    sheet_s: float = 0.0
    llm_s: float = 0.0
    error: str | None = None
    error_kind: ErrorKind | None = None
    error_detail: str | None = None
    input_tokens: int | None = None
    thinking_tokens: int | None = None
    output_tokens: int | None = None

    @property
    def glitchy(self) -> bool:
        return self.verdict is Verdict.GLITCHY


class ReviewReason(StrEnum):
    NOT_CONNECTED = "Connect Google Drive on your Account page first"
    NOT_SAVED = "The video was not saved here: use Download"
    NOT_STARTED = "The AI check did not start"
    QUEUE_FAILED = "Could not start the AI check"
    VIDEO_GONE = "The video file is gone"
    CUT_OFF = "Cut off by a restart"
    TIMED_OUT = "Took too long"
    UNEXPECTED = "Could not finish: use Download"

    @classmethod
    def final(cls) -> frozenset[ReviewReason]:
        return frozenset(
            {cls.NOT_CONNECTED, cls.NOT_SAVED, cls.VIDEO_GONE, cls.CUT_OFF},
        )


CHECK_FAILED = "AI check failed"


class StoredCloneAiCheck(CloneAiCheck):
    id: int
    user_id: int | None = None
    job_id: str | None = None
    file_index: int | None = None
    created_at: float

    @property
    def decision(self) -> str:
        if self.verdict is None:
            if self.error_kind == ErrorKind.QUOTA:
                return "not done (AI busy or daily limit reached)"
            return "not done"
        return "good" if self.verdict is Verdict.GOOD else "glitch"

    @property
    def shown_error(self) -> str | None:
        if not self.error:
            return None
        return self.error if self.error_kind else CHECK_FAILED


class ReviewStatus(StrEnum):
    CHECKING = "checking"
    UPLOADING = "uploading"
    DONE = "done"
    FAILED = "failed"


class CloneFromLink(BaseModel):
    id: int
    job_id: str
    file_index: int
    user_id: int
    status: ReviewStatus
    check_id: int | None = None
    folder_name: str | None = None
    drive_file_id: str | None = None
    drive_url: str | None = None
    error: str | None = None
    path: str | None = None
    attempts: int = 0
    created_at: float
    started_at: float | None = None
    finished_at: float | None = None
    check: StoredCloneAiCheck | None = None

    @property
    def running(self) -> bool:
        return self.status in (ReviewStatus.CHECKING, ReviewStatus.UPLOADING)

    def cut_off(self, now: float, stale_s: float) -> bool:
        return (
            self.running
            and self.started_at is not None
            and self.started_at < now - stale_s
        )
