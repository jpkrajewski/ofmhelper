# Copyright (C) 2026 jpkrajewski

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

from ofmhelpers.db.farm_macs.schema import Mac, TransportKind


class EnrolRequest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore")

    code: Annotated[str, Field(min_length=16, max_length=200)]
    name: Annotated[str, Field(max_length=120)] = ""
    transport: TransportKind
    public_key: Annotated[str, Field(max_length=100)] | None = None
    farm_version: Annotated[str, Field(max_length=64)] = ""


class AddedMac(BaseModel):
    model_config = ConfigDict(frozen=True)

    mac: Mac
    code: str
    command: str


class MacView(BaseModel):
    model_config = ConfigDict(frozen=True)

    mac: Mac
    tampered: bool
    online: bool
    upstream: str
    iphones: int | None


class Portal(BaseModel):
    model_config = ConfigDict(frozen=True)

    signed_in: bool
    admin: bool
    email: str = ""
    views: list[MacView] = Field(default_factory=list)
