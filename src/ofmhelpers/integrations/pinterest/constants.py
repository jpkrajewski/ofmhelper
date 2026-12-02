# Copyright (C) 2026 jpkrajewski

from functools import lru_cache

from pydantic import BaseModel, ConfigDict


class PinterestConstants(BaseModel):
    model_config = ConfigDict(frozen=True)

    source_url: str = "/pin-creation-tool/"
    pws_handler: str = "www/pin-creation-tool.js"
    domain: str = "pinterest.com"
    host: str = "www.pinterest.com"
    upload_host: str = "pinterest-media-upload.s3.amazonaws.com"


@lru_cache(maxsize=1)
def pinterest_constants() -> PinterestConstants:
    return PinterestConstants()
