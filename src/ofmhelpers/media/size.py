# Copyright (C) 2026 jpkrajewski

from pydantic import BaseModel, ConfigDict


class Size(BaseModel):
    model_config = ConfigDict(frozen=True)
    width: int
    height: int
