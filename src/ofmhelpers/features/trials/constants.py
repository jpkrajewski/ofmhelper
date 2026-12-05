# Copyright (C) 2026 jpkrajewski

import re
from enum import StrEnum
from functools import lru_cache
from pathlib import Path

from pydantic import BaseModel, ConfigDict, TypeAdapter


class TrialsPhase(StrEnum):
    GENERATE = "Making trials"
    REMAKE = "Making one trial"
    CAPTIONS = "Writing captions"
    UPLOAD = "Uploading"


class TrialsConstants(BaseModel):
    model_config = ConfigDict(frozen=True)
    nothing_new: str = "No new reels in POSTED"
    sdr_device: str = "iphone16_usa"
    choices: int = 5
    rules: str = (
        "You caption adult promo reels for social media. You are given a reel "
        "and answer strictly as JSON."
    )
    notes: str = """Watch this reel and answer as JSON:
{"transcript": "<what is said, verbatim or empty>", "description": "<what "
    "happens, one or two plain sentences>"}"""
    captions: str = """A reel from a creator's phone: {description}
Spoken: {transcript}

Write {choices} different Snapchat captions for it, as JSON:
{{"captions": ["<first>", "<second>", ...]}}
Rules for each: at most 7 words; lower case; funny, teasing, scroll-stopping;
the voice of the person in the reel, never a commentator; no hashtags, no
emojis, no quotes. Each a different idea, not the same joke reworded."""
    word: re.Pattern[str] = re.compile(r"[a-z]+")
    batch: int = 20
    restarts_max: int = 2
    no_reel: str = "No such reel"
    not_generated: str = "Not generated yet"
    no_poster: str = "No poster"
    stopped: str = "Stopped by an update: upload again"
    ai_height: int = 640
    ai_fps: int = 10
    preview_height: int = 1920
    preview_maxrate: str = "8M"
    lock_s: int = 30
    caption_max: int = 80
    download_failed: str = "Could not download it from Drive"
    source_gone: str = "Source video is gone from Drive"
    pipeline: str = "snapchat_iphone16_usa"
    folder_lock_s: int = 60


@lru_cache(maxsize=1)
def trials_constants() -> TrialsConstants:
    return TrialsConstants()


@lru_cache(maxsize=1)
def blocked_words() -> frozenset[str]:
    raw = Path(__file__).with_name("blocked_words.json").read_text(encoding="utf-8")
    return TypeAdapter(frozenset[str]).validate_json(raw)
