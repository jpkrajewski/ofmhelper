# Copyright (C) 2026 jpkrajewski

import re
from functools import lru_cache
from pathlib import Path

from pydantic import BaseModel, ConfigDict, TypeAdapter


class PromptAddon(BaseModel):
    key: str
    label: str
    text: str
    check: bool = False


@lru_cache(maxsize=1)
def prompt_addons() -> list[PromptAddon]:
    addons = Path(__file__).with_name("addons.json").read_bytes()
    return TypeAdapter(list[PromptAddon]).validate_json(addons)


class CloneConstants(BaseModel):
    model_config = ConfigDict(frozen=True)

    frame_px: int = 480
    compare_height: int = 720
    compare_timeout_s: int = 300
    gone: str = "No such example"
    not_a_clone: str = "Not a finished clone with its video and source on this server"
    source_thumb_px: int = 400
    sha256: re.Pattern[str] = re.compile(r"[0-9a-f]{64}")


@lru_cache(maxsize=1)
def clone_constants() -> CloneConstants:
    return CloneConstants()
