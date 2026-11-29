# Copyright (C) 2026 jpkrajewski

import math

from pydantic import BaseModel, ConfigDict, Field

from ofmhelpers.features.clone_long.constants import clone_long_constants
from ofmhelpers.features.clone_long.domain.enums import JobState, PieceState


class Shape(BaseModel):
    model_config = ConfigDict(frozen=True)

    width: int
    height: int

    @property
    def ratio(self) -> float:
        return self.width / self.height

    def nearest(self, ratios: list[str]) -> str:

        def distance(text: str) -> float:
            width_text, height_text = text.split(":")
            return abs(math.log(self.ratio / (int(width_text) / int(height_text))))

        return min(ratios, key=distance)

    def size_at(self, height: int) -> Shape:
        even_height = height - height % 2
        width = round(even_height * self.ratio)
        return Shape(width=width - width % 2, height=even_height)

    def within(self, side: int) -> Shape | None:
        if min(self.width, self.height) <= side:
            return None
        landscape = self.width >= self.height
        return self.size_at(side if landscape else round(side / self.ratio))


class VideoRequest(BaseModel):
    model_config = ConfigDict(frozen=True)

    provider: str
    model: str
    prompt: str
    source_image: str
    source_video: str
    width: int = Field(gt=0)
    height: int = Field(gt=0)
    duration: float = Field(gt=0)
    resolution: str
    audio: bool = False
    chain: bool = False
    colour_match: bool = False

    @property
    def shape(self) -> Shape:
        return Shape(width=self.width, height=self.height)


class ProviderCapabilities(BaseModel):
    model_config = ConfigDict(frozen=True)

    max_reference_duration: int
    min_duration: int
    max_duration: int
    supported_resolutions: tuple[str, ...]
    supported_aspect_ratios: tuple[str, ...]
    supports_audio: bool
    supports_chaining: bool
    supports_idempotency: bool


class PiecePlan(BaseModel):
    model_config = ConfigDict(frozen=True)

    index: int
    start: float
    duration: float
    provider_duration: int


class VideoPlan(BaseModel):
    model_config = ConfigDict(frozen=True)

    pieces: tuple[PiecePlan, ...]
    total_duration: float
    aspect_ratio: str
    estimated_credits: float
    estimated_usd: float

    @property
    def count(self) -> int:
        return len(self.pieces)

    def usd_of(self, piece: PiecePlan) -> float:
        return round(self.estimated_usd * piece.duration / self.total_duration, 2)


class PieceRecord(BaseModel):
    index: int
    state: PieceState = PieceState.PENDING
    attempts: int = 0
    provider_task_id: str | None = None
    input_path: str | None = None
    output_path: str | None = None
    last_error: str | None = None
    next_retry_at: float | None = None

    @property
    def slot(self) -> int:
        tries_before = max(self.attempts - 1, 0)
        return tries_before * clone_long_constants().attempt_slots + self.index


class JobRecord(BaseModel):
    id: str
    state: JobState = JobState.PENDING
    request: VideoRequest
    plan: VideoPlan | None = None
    pieces: list[PieceRecord] = Field(default_factory=list)
    attempts: int = 0
    error_code: str | None = None
    error_message: str | None = None
    output_path: str | None = None
    assembled_pieces: int = 0
    next_retry_at: float | None = None
    lease_until: float | None = None
    lease_token: str | None = None
    version: int = 0
    correlation_id: str | None = None
    created_at: float | None = None
    updated_at: float | None = None
    started_at: float | None = None
    finished_at: float | None = None

    @property
    def succeeded_pieces(self) -> list[PieceRecord]:
        found: list[PieceRecord] = []
        for piece in self.pieces:
            if piece.state != PieceState.SUCCEEDED:
                break
            found.append(piece)
        return found

    @property
    def unjoined(self) -> bool:
        return self.assembled_pieces < len(self.succeeded_pieces)

    @property
    def next_piece(self) -> PieceRecord | None:
        for piece in self.pieces:
            if piece.state != PieceState.SUCCEEDED:
                return piece
        return None

    @property
    def all_generated(self) -> bool:
        return bool(self.pieces) and self.next_piece is None

    @property
    def assembled_all(self) -> bool:
        return self.all_generated and self.assembled_pieces == len(self.pieces)
