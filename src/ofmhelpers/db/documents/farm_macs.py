# Copyright (C) 2026 jpkrajewski

from pydantic import BaseModel, ConfigDict


class MacHealth(BaseModel):
    model_config = ConfigDict(frozen=True)

    ok: bool
    iphones: int | None = None
    latency_ms: int | None = None
    error: str | None = None
