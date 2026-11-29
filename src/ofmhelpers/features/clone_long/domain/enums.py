# Copyright (C) 2026 jpkrajewski

from enum import StrEnum


class JobState(StrEnum):
    PENDING = "pending"
    VALIDATING = "validating"
    PLANNING = "planning"
    GENERATING = "generating"
    ASSEMBLING = "assembling"
    AWAITING_CONTINUE = "awaiting_continue"
    REGISTERING = "registering"
    RETRY_WAIT = "retry_wait"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    REFUSED = "refused"
    CANCELLED = "cancelled"

    @property
    def runnable(self) -> bool:
        return self in (
            JobState.PENDING,
            JobState.VALIDATING,
            JobState.PLANNING,
            JobState.GENERATING,
            JobState.ASSEMBLING,
            JobState.REGISTERING,
            JobState.RETRY_WAIT,
        )

    @property
    def stopped(self) -> bool:
        return self in (JobState.FAILED, JobState.REFUSED)

    @property
    def needs_provider_key(self) -> bool:
        return self not in (JobState.ASSEMBLING, JobState.REGISTERING)


class PieceState(StrEnum):
    PENDING = "pending"
    CUTTING = "cutting"
    SUBMITTING = "submitting"
    GENERATING = "generating"
    DOWNLOADING = "downloading"
    SUCCEEDED = "succeeded"
    RETRY_WAIT = "retry_wait"
    FAILED = "failed"
    REFUSED = "refused"
    CANCELLED = "cancelled"
