# Copyright (C) 2026 jpkrajewski

from functools import lru_cache

from pydantic import BaseModel, ConfigDict


class IntegrationsConstants(BaseModel):
    model_config = ConfigDict(frozen=True)

    retry_statuses: tuple[int, ...] = (500, 502, 503, 504)


@lru_cache(maxsize=1)
def integrations_constants() -> IntegrationsConstants:
    return IntegrationsConstants()
