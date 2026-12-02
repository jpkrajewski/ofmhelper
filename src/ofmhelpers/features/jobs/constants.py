# Copyright (C) 2026 jpkrajewski

import re
from functools import lru_cache

from pydantic import BaseModel, ConfigDict


class JobsConstants(BaseModel):
    model_config = ConfigDict(frozen=True)

    page: str = "/account"
    no_job: str = "Job not found"
    count: str = "restarts"
    deactivated: str = "Not run: the account was deactivated"
    fallback: str = "Failed"
    who: re.Pattern[str] = re.compile(r"^([A-Za-z][\w.\- ]{1,23}): (.+)$", re.DOTALL)
    said_max: int = 240
    key_reasons: frozenset[str] = frozenset({"No credits", "Wrong API key"})
    downloader_prefix: re.Pattern[str] = re.compile(
        r"^(?:\w+: )?(?:ERROR: )?(?:\[[\w:.-]+\](?:\[error\])? )?(?:[\w-]+: )?",
        re.IGNORECASE,
    )
    advice: re.Pattern[str] = re.compile(
        r";\s*please report|\.\s*use --|\s*\(caused by",
        re.IGNORECASE,
    )
    download_said_max: int = 120
    saving: str = "Generated. Saving…"
    original: str = "original"


@lru_cache(maxsize=1)
def jobs_constants() -> JobsConstants:
    return JobsConstants()
