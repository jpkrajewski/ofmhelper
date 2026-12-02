# Copyright (C) 2026 jpkrajewski

from functools import lru_cache

from pydantic import BaseModel, ConfigDict


class LegalConstants(BaseModel):
    model_config = ConfigDict(frozen=True)

    updated: str = "8 November 2026"
    telegram: str = "https://t.me/ascendonboard"


@lru_cache(maxsize=1)
def legal_constants() -> LegalConstants:
    return LegalConstants()
