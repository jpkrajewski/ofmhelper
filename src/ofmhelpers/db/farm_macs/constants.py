# Copyright (C) 2026 jpkrajewski

from functools import lru_cache

from pydantic import BaseModel, ConfigDict


class FarmMacsConstants(BaseModel):
    model_config = ConfigDict(frozen=True)

    seq_max: int = 250
    seq_tries: int = 5
    id_format: str = "mac-{seq:02d}"


@lru_cache(maxsize=1)
def farm_macs_constants() -> FarmMacsConstants:
    return FarmMacsConstants()
