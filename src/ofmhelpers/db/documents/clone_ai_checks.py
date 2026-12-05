# Copyright (C) 2026 jpkrajewski

from enum import StrEnum

from pydantic import BaseModel, Field


class GlitchSeverity(StrEnum):
    MINOR = "minor"
    BLOCKING = "blocking"


class Glitch(BaseModel):
    at_s: float = Field(
        description="When it shows: the time label of the still, in seconds.",
    )
    what: str = Field(description="What is wrong, a few words, e.g. 'no belly button'.")
    severity: GlitchSeverity = Field(
        description="blocking: stops the reel from being posted; minor: noticeable"
        " but postable.",
    )
