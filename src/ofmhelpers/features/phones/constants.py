# Copyright (C) 2026 jpkrajewski

from functools import lru_cache

from pydantic import BaseModel, ConfigDict


class PhonesConstants(BaseModel):
    model_config = ConfigDict(frozen=True)

    prefix: str = "phones-"
    suffix: str = ".json.enc"
    marker: str = "last-revision"
    phone_headers: list[str] = [
        "Phone",
        "Phone number",
        "Model",
        "Color",
        "Owner",
    ]


@lru_cache(maxsize=1)
def phones_constants() -> PhonesConstants:
    return PhonesConstants()
