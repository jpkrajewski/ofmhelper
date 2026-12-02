# Copyright (C) 2026 jpkrajewski

from pydantic import BaseModel, Field

from ofmhelpers.config import settings
from ofmhelpers.features.clone_pricing.constants import clone_pricing_constants
from ofmhelpers.features.forms import FormModel, ImageFiles, PaidForm, VideoFiles


def default_prompt() -> str:
    return settings.web.clone_default_prompt


class CloneSubmission(FormModel):
    prompt: str = Field(default_factory=default_prompt, min_length=1)
    resolution: str = clone_pricing_constants().default_resolution
    audio: bool = False
    export: str = ""
    mirror: bool = False
    image: ImageFiles
    image_manifest: str = "[]"
    videos: VideoFiles
    videos_manifest: str = "[]"


class CloneForm(BaseModel):
    paid_form: PaidForm
    submitted: CloneSubmission
