# Copyright (C) 2026 jpkrajewski

import re
from functools import lru_cache

from pydantic import BaseModel, ConfigDict


class FarmConstants(BaseModel):
    model_config = ConfigDict(frozen=True)

    cookie: str = "__Host-farm"
    issuer: str = "farm-gateway"
    monitor_name: str = "Farm monitor"
    monitor_address: str = "127.0.0.1"
    all_models: str = "*"
    health_path: str = "/health"
    phones_path: str = "/api/phones"
    enrol_bucket: str = "farm_enroll"
    enrol_window_s: int = 60
    token_bytes: int = 32
    session_id_bytes: int = 32
    code_bytes: int = 24
    sid_chars: int = 16
    websocket: str = "websocket"
    reads: frozenset[str] = frozenset({"GET", "HEAD"})
    upstream_prefix: str = "farm_"
    cache_size: int = 2048
    poll_workers: int = 8
    user_agent_max: int = 300
    health_error_max: int = 200
    health_body_max: int = 65536
    wireguard_key_bytes: int = 32
    mac_uri: re.Pattern[str] = re.compile(
        r"/m/([a-z0-9][a-z0-9-]{0,31})(/[^?]*)?(\?.*)?",
    )
    wireguard_key: re.Pattern[str] = re.compile(r"[A-Za-z0-9+/]{43}=")
    handoff_path: str = "/_farm/handoff"
    admin_next: str = "/admin/farm"


@lru_cache(maxsize=1)
def farm_constants() -> FarmConstants:
    return FarmConstants()
