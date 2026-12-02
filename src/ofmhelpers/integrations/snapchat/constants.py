# Copyright (C) 2026 jpkrajewski

import re
from functools import lru_cache

from pydantic import BaseModel, ConfigDict


class SnapchatConstants(BaseModel):
    model_config = ConfigDict(frozen=True)

    root: str = "https://www.snapchat.com"
    next_data: re.Pattern[str] = re.compile(
        r'<script id="__NEXT_DATA__" type="application/json">(.*?)</script>',
        re.DOTALL,
    )
    host: str = "www.snapchat.com"
    cdn: str = "https://cf-st.sc-cdn.net/fake"
    hour_s: int = 3600


@lru_cache(maxsize=1)
def snapchat_constants() -> SnapchatConstants:
    return SnapchatConstants()
