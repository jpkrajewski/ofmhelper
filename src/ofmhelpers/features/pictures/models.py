# Copyright (C) 2026 jpkrajewski

from pydantic import BaseModel, Field

from ofmhelpers.features.forms import FormModel, ImageFiles, PaidForm, Stripped


class PresetSubmission(FormModel):
    name: Stripped = Field(min_length=1, max_length=80)
    prompt: Stripped = Field(min_length=1, max_length=20000)
    aspect_ratio: str = Field("", max_length=16)
    images: ImageFiles


class PresetEditSubmission(PresetSubmission):
    keep: list[int] = Field(default_factory=list)


class PictureSubmission(FormModel):
    preset: int
    pictures: ImageFiles
    pictures_manifest: str = "[]"


class PictureRunForm(BaseModel):
    paid_form: PaidForm
    submitted: PictureSubmission
