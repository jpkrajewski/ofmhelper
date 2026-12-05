# Copyright (C) 2026 jpkrajewski

import re
from functools import lru_cache

from pydantic import BaseModel, ConfigDict


class AssetsConstants(BaseModel):
    model_config = ConfigDict(frozen=True)

    key_prefix: str = "refs:used:"
    digest: re.Pattern[str] = re.compile(r"[0-9a-f]{64}")
    edit_staging: str = ".edit"


@lru_cache(maxsize=1)
def assets_constants() -> AssetsConstants:
    return AssetsConstants()
