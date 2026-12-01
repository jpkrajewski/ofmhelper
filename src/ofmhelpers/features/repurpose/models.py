# Copyright (C) 2026 jpkrajewski

from pydantic import BaseModel, Field, field_validator

from ofmhelpers.config import settings
from ofmhelpers.features.forms import FormModel, VideoFiles, at_most
from ofmhelpers.features.jobs.models import TaskCard
from ofmhelpers.features.repurpose.constants import DEFAULT_COPIES, MirrorChoice
lazy from ofmhelpers.db.drive_folders.schema import DriveUpload


class RepurposeSubmission(FormModel):
    video: VideoFiles
    video_manifest: str = "[]"
    copies: int = Field(DEFAULT_COPIES, ge=1)
    mirror: MirrorChoice = MirrorChoice.RANDOM
    creator: int | None = Field(None, ge=1)

    @field_validator("copies")
    @classmethod
    def _at_most_max_copies(cls, copies: int) -> int:
        return at_most(copies, settings.repurpose.max_copies)


class SpoofQuery(BaseModel):
    video: list[str] = Field(default_factory=list)
    creator: int | None = Field(None, ge=1)


class RepurposeCard(TaskCard):
    mirrored: bool | None = None
    turn: float | None = None
    preset: str | None = None
    strength: float | None = None
    picture_tries: int | None = None
    audio_tries: int | None = None
    mirror_choice: MirrorChoice = MirrorChoice.RANDOM
    kept_first_sound: bool = False
    creator_id: int | None = None
    creator_name: str | None = None
    drive_uploads: list[DriveUpload] = Field(default_factory=list)
