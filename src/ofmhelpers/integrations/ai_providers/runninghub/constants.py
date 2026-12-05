# Copyright (C) 2026 jpkrajewski

from functools import lru_cache

from pydantic import BaseModel, ConfigDict


class RunninghubConstants(BaseModel):
    model_config = ConfigDict(frozen=True)

    host: str = "www.runninghub.ai"
    files_host: str = "fake-files.runninghub.ai"
    fake_api: str = "/openapi/v2/"
    provider: str = "RunningHub"
    auth: frozenset[int] = frozenset(
        {412, 435, 436, 801, 802, 806, 811, 1002, 1014, 1602},
    )
    no_credits: frozenset[int] = frozenset({416, 812})
    rate_limited: frozenset[int] = frozenset({415, 421, 814, 1003, 1011, 1520})
    retryable: frozenset[int] = frozenset(
        {500, 808, 1000, 1005, 1006, 1010, 1012, 1015, 1504, 1517, 1519},
    )
    refused: frozenset[int] = frozenset({1501, 1505})
    http_unauthorized: int = 401
    http_rate_limited: int = 429
    wire_type: str = "x-wire"


@lru_cache(maxsize=1)
def runninghub_constants() -> RunninghubConstants:
    return RunninghubConstants()
