# Copyright (C) 2026 jpkrajewski

from pydantic import BaseModel, Field

from ofmhelpers.features.clone_long.constants import clone_long_constants
from ofmhelpers.features.forms import (
    FormModel,
    ImageFiles,
    PaidForm,
    Stripped,
    Upper,
    VideoFiles,
)


class LongCloneSubmission(FormModel):
    prompt: Stripped = Field("", max_length=2000)
    resolution: Upper = clone_long_constants().default_resolution
    image: ImageFiles
    image_manifest: str = "[]"
    video: VideoFiles
    video_manifest: str = "[]"


class LongCloneForm(BaseModel):
    paid_form: PaidForm
    submitted: LongCloneSubmission
