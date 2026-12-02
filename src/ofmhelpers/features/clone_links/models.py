# Copyright (C) 2026 jpkrajewski

from pydantic import BaseModel, Field, computed_field

from ofmhelpers.config import settings
from ofmhelpers.features.clone.models import default_prompt
from ofmhelpers.features.clone_links.constants import clone_links_constants
from ofmhelpers.features.clone_links.links import (
    BadLine,
)
from ofmhelpers.features.clone_pricing.constants import clone_pricing_constants
from ofmhelpers.features.forms import FormModel, ImageFiles, PaidForm


def default_export() -> str:
    return settings.exports.default


class CloneLinksSubmission(FormModel):
    prompt: str = Field(default_factory=default_prompt, min_length=1)
    resolution: str = clone_pricing_constants().default_resolution
    audio: bool = False
    export: str = Field(default_factory=default_export)
    mirror: bool = False
    image: ImageFiles
    image_manifest: str = "[]"
    links: list[str] = Field(default_factory=list)
    batch: str | None = Field(None, pattern=clone_links_constants().batch_pattern)


class CloneLinksForm(BaseModel):
    paid_form: PaidForm
    submitted: CloneLinksSubmission


class CheckRefused(BaseModel):
    message: str
    lines: list[BadLine] = Field(default_factory=list)


class CheckedLinks(BaseModel):
    links: list[str]


class RecreateLinks(BaseModel):
    links: list[str]


class PreviewsRequest(BaseModel):
    urls: list[str] = Field(min_length=1, max_length=500)
    provider: str = ""
    resolution: str = ""


class LinkPreview(BaseModel):
    url: str
    seconds: float | None = None
    thumb_url: str | None = None
    max_s: int
    too_long: bool = False
    credits: float = 0.0
    usd: float = 0.0
    error: str | None = None

    @computed_field  # type: ignore[prop-decorator]
    @property
    def ready(self) -> bool:
        return self.error is None and self.seconds is not None and not self.too_long
