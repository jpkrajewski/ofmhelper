# Copyright (C) 2026 jpkrajewski

import re
from functools import lru_cache

from pydantic import BaseModel, ConfigDict


class XConstants(BaseModel):
    model_config = ConfigDict(frozen=True)

    root: str = "https://x.com"
    logged_out_posts: int = 5
    answer: re.Pattern[str] = re.compile(
        r'kind:"Result\.Ok",value:"((?:[^"\\]|\\.)*)"',
        re.DOTALL,
    )
    js_escape: re.Pattern[str] = re.compile(r"\\(?:x([0-9a-fA-F]{2})|(.))", re.DOTALL)
    small_avatar: str = "_normal."
    big_avatar: str = "_400x400."
    host: str = "x.com"
    hour_s: int = 3600
    snowflake_time_shift: int = 22
    snowflake_epoch_ms: int = 1288834974657
    schema_snowflake_time_shift: int = 22


@lru_cache(maxsize=1)
def x_constants() -> XConstants:
    return XConstants()
