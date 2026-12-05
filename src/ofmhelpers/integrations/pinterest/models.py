# Copyright (C) 2026 jpkrajewski

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator


class UploadStatus(StrEnum):
    REGISTERED = "registered"
    PROCESSING = "processing"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    UNKNOWN = ""


class ResourceStatus(StrEnum):
    SUCCESS = "success"
    FAILURE = "failure"
    UNKNOWN = ""


class ResourceError(BaseModel):
    model_config = ConfigDict(extra="ignore")

    message: str = ""
    code: int | None = None
    http_status: int | None = None


class ResourceResponse(BaseModel):
    model_config = ConfigDict(extra="ignore")

    status: ResourceStatus = ResourceStatus.UNKNOWN
    message: str = ""
    data: Any = None
    error: ResourceError | None = None

    @field_validator("status", mode="before")
    @classmethod
    def _unlisted_is_unknown(cls, value: str) -> ResourceStatus:
        try:
            return ResourceStatus(value)
        except ValueError:  # silent: a status Pinterest added since reads as unknown
            return ResourceStatus.UNKNOWN


class Envelope(BaseModel):
    model_config = ConfigDict(extra="ignore")

    resource_response: ResourceResponse


class PinterestAccount(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: str
    username: str


class PinterestBoard(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: str
    name: str
    privacy: str = "public"


class UploadSlot(BaseModel):
    model_config = ConfigDict(extra="ignore")

    upload_id: str
    upload_url: str
    upload_parameters: dict[str, str] = Field(default_factory=dict)


class UploadState(BaseModel):
    model_config = ConfigDict(extra="ignore")

    upload_id: str
    status: UploadStatus = UploadStatus.UNKNOWN
    signature: str | None = None
    failure_code: int | str | None = None

    @field_validator("status", mode="before")
    @classmethod
    def _unlisted_is_unknown(cls, value: str) -> UploadStatus:
        try:
            return UploadStatus(value)
        except ValueError:  # silent: a status Pinterest added since reads as unknown
            return UploadStatus.UNKNOWN

    @property
    def done(self) -> bool:
        return self.status is UploadStatus.SUCCEEDED and bool(self.signature)

    @property
    def failed(self) -> bool:
        failed = self.status is UploadStatus.FAILED
        return failed or self.failure_code not in (None, 0, "")


class Media(BaseModel):
    signature: str
    width: int
    height: int
    video: bool = False
    cover_signature: str | None = None


class PinDraft(BaseModel):
    board_id: str
    media: Media
    title: str = ""
    description: str = ""
    link: str = ""


class CreatedPin(BaseModel):
    id: str

    @property
    def url(self) -> str:
        return f"https://www.pinterest.com/pin/{self.id}/"


class _BlockStyle(BaseModel):
    height: int = 100
    width: int = 100
    x_coord: int = 0
    y_coord: int = 0


class _Block(BaseModel):
    block_style: _BlockStyle = Field(default_factory=_BlockStyle)
    tracking_id: str
    type: int
    image_signature: str | None = None
    video_signature: str | None = None


class _Clip(BaseModel):
    clip_type: int
    end_time_ms: int = -1
    is_converted_from_image: bool = False
    source_media_height: int
    source_media_width: int
    start_time_ms: int = -1


class _Page(BaseModel):
    blocks: list[_Block]
    clips: list[_Clip]
    layout: int = 0
    style: dict[str, str] = Field(
        default_factory=lambda: {"background_color": "#FFFFFF"},
    )


class _StoryMeta(BaseModel):
    pin_title: str
    pin_image_signature: str
    canvas_aspect_ratio: float


class _Story(BaseModel):
    metadata: _StoryMeta
    pages: list[_Page]


class PinCreate(BaseModel):
    alt_text: str = ""
    allow_shopping_rec: bool = True
    board_id: str
    description: str
    fields: list[str] = Field(
        default_factory=lambda: [
            "pin.id",
            "pin.image_signature",
            "pin.story_pin_data_id",
        ],
    )
    is_comments_allowed: bool = True
    is_unified_builder: bool = True
    link: str
    method: str = "uploaded"
    story_pin: str
    user_mention_tags: str = "[]"

    @classmethod
    def of(cls, draft: PinDraft, tracking_id: str) -> PinCreate:
        media = draft.media
        if media.video:
            block = _Block(
                tracking_id=tracking_id,
                type=3,
                video_signature=media.signature,
            )
        else:
            block = _Block(
                tracking_id=tracking_id,
                type=2,
                image_signature=media.signature,
            )
        story = _Story(
            metadata=_StoryMeta(
                pin_title=draft.title,
                pin_image_signature=media.cover_signature or media.signature,
                canvas_aspect_ratio=media.width / media.height,
            ),
            pages=[
                _Page(
                    blocks=[block],
                    clips=[
                        _Clip(
                            clip_type=1 if media.video else 0,
                            source_media_height=media.height,
                            source_media_width=media.width,
                        ),
                    ],
                ),
            ],
        )
        return cls(
            board_id=draft.board_id,
            description=draft.description,
            link=draft.link,
            story_pin=story.model_dump_json(exclude_none=True),
        )
