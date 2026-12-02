# Copyright (C) 2026 jpkrajewski

from functools import lru_cache

from pydantic import BaseModel, ConfigDict


class ApifyConstants(BaseModel):
    model_config = ConfigDict(frozen=True)

    wait_s: int = 60
    read_timeout_s: int = 30
    http_unauthorized: int = 401
    http_payment_required: int = 402
    http_forbidden: int = 403
    http_server_error: int = 500
    read_tries: int = 5
    read_retry_wait_s: float = 3.0
    host: str = "api.apify.com"
    reel_scraper: str = "apify~instagram-reel-scraper"
    profile_scraper: str = "apify~instagram-profile-scraper"
    x_scraper: str = "kaitoeasyapi~twitter-x-data-tweet-scraper-pay-per-result-cheapest"
    x_min_rows: int = 15
    snowflake_time_shift: int = 22
    broke_key: str = "fake-apify-broke"
    wrong_key: str = "fake-apify-wrong"
    usd_per_reel: float = 0.0026
    start_usd: float = 0.001
    credit_usd: float = 5.0
    tweet: str = "tweet"
    mock_tweet: str = "mock_tweet"


@lru_cache(maxsize=1)
def apify_constants() -> ApifyConstants:
    return ApifyConstants()
