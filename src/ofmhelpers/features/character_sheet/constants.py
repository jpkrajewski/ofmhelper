# Copyright (C) 2026 jpkrajewski

from functools import lru_cache

from pydantic import BaseModel, ConfigDict


class CharacterSheetConstants(BaseModel):
    model_config = ConfigDict(frozen=True)

    sheet_name: str = "character_sheet.png"


@lru_cache(maxsize=1)
def character_sheet_constants() -> CharacterSheetConstants:
    return CharacterSheetConstants()
