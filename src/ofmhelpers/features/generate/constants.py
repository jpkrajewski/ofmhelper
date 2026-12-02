# Copyright (C) 2026 jpkrajewski

from functools import lru_cache

from pydantic import BaseModel, ConfigDict


class GenerateConstants(BaseModel):
    model_config = ConfigDict(frozen=True)

    tasks: frozenset[str] = frozenset({"ai"})
    clone_tasks: frozenset[str] = frozenset({"clone", "clone_links", "clone_long"})
    pending_message: dict[str, str] = {
        "image": "Generating image…",
        "video": "Generating video… this can take a few minutes.",
    }


@lru_cache(maxsize=1)
def generate_constants() -> GenerateConstants:
    return GenerateConstants()
