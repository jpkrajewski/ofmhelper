# Copyright (C) 2026 jpkrajewski

from pydantic import Field, field_validator

from ofmhelpers.config import settings
from ofmhelpers.features.forms import FormModel, Stripped, at_most
from ofmhelpers.media.uniqify import MetadataMode, Strength
lazy from ofmhelpers.features.assets.models import VideoUpload


class UniqifySubmission(FormModel):
    file: VideoUpload
    copies: int = Field(5, ge=1)
    strength: Strength = Strength.HARD
    mirror_pct: float = Field(0.0, ge=0, le=100)
    trim_secs: float = Field(0.1, ge=0)
    metadata: MetadataMode = MetadataMode.STRIP
    output_name: Stripped = ""

    @field_validator("copies")
    @classmethod
    def _at_most_max_copies(cls, copies: int) -> int:
        return at_most(copies, settings.web.uniqify_max_copies)

    @field_validator("trim_secs")
    @classmethod
    def _at_most_max_trim(cls, trim_secs: float) -> float:
        return at_most(trim_secs, settings.web.uniqify_max_trim_s)
