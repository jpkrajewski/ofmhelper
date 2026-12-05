# Copyright (C) 2026 jpkrajewski

from functools import lru_cache

from pydantic import BaseModel, ConfigDict


class ConfigConstants(BaseModel):
    model_config = ConfigDict(frozen=True)

    scan_times_msg: str = "OFM_ACCOUNTS_SCAN_TIMES must be HH:MM, comma-separated"
    stacked_key_prefix: str = "stacked_api_key_"
    session_secret_min_length: int = 32
    m_per_degree: float = 111_320.0
    port_max: int = 65_535


@lru_cache(maxsize=1)
def config_constants() -> ConfigConstants:
    return ConfigConstants()
