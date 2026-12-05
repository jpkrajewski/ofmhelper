# Copyright (C) 2026 jpkrajewski

import re
from functools import lru_cache

from pydantic import BaseModel, ConfigDict


class OfmhelpersConstants(BaseModel):
    model_config = ConfigDict(frozen=True)

    mask: str = "[REDACTED]"
    key_shapes: tuple[str, ...] = (
        r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}:[0-9a-f]{32,}",
        r"ek_live_[A-Za-z0-9_-]{8,}",
        r"(?<![A-Za-z0-9_-])sk-[A-Za-z0-9]{32,}",
        r"gsk_[A-Za-z0-9]{16,}",
        r"csk-[A-Za-z0-9]{16,}",
        r"AIza[0-9A-Za-z_-]{30,}",
        r"apify_api_[A-Za-z0-9]{16,}",
        r"(?<!\d)\d{8,10}:[A-Za-z0-9_-]{35}(?![A-Za-z0-9_-])",
        r"Bearer\s+[A-Za-z0-9._~+/-]{16,}=*",
    )
    param_names: str = (
        r"access_token|api[_-]?key|apikey|auth|code|credential|key|password|refresh_token"
        r"|sessionid|sig|signature|state|token"
        r"|X-Amz-[A-Za-z-]+|X-Goog-[A-Za-z-]+"
    )
    path_tokens: re.Pattern[str] = re.compile(r"(/password/|/files/ai/)[^/?#\s'\"]+")

    @property
    def keys(self) -> re.Pattern[str]:
        return re.compile("|".join(self.key_shapes))

    @property
    def params(self) -> re.Pattern[str]:
        return re.compile(rf"(?i)([?&](?:{self.param_names})=)[^&\s'\"]+")


@lru_cache(maxsize=1)
def ofmhelpers_constants() -> OfmhelpersConstants:
    return OfmhelpersConstants()
