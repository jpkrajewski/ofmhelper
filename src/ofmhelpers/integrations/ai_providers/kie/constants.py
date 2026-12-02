# Copyright (C) 2026 jpkrajewski

from functools import lru_cache

from pydantic import BaseModel, ConfigDict


class KieConstants(BaseModel):
    model_config = ConfigDict(frozen=True)

    result_host: str = "fake-results.kie.ai"
    ok_code: int = 200
    auth_codes: frozenset[int] = frozenset({401, 403})
    no_credits: int = 402
    rate_limited: int = 429
    provider: str = "kie.ai"
    retryable_codes: frozenset[int] = frozenset({408, 455, 500, 502, 503, 504})


@lru_cache(maxsize=1)
def kie_constants() -> KieConstants:
    return KieConstants()
