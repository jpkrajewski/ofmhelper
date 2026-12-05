# Copyright (C) 2026 jpkrajewski

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, computed_field

from ofmhelpers.db.farm_macs.schema import Mac, TransportKind
from ofmhelpers.features.farm.constants import farm_constants
from ofmhelpers.features.farm.schema import StateStatus


class FarmStateMac(BaseModel):
    model_config = ConfigDict(frozen=True)

    mac: Annotated[Mac, Field(exclude=True)]
    upstream: str

    @computed_field
    @property
    def id(self) -> str:
        return self.mac.id

    @computed_field
    @property
    def seq(self) -> int:
        return self.mac.seq

    @computed_field
    @property
    def status(self) -> StateStatus:
        return StateStatus(self.mac.status.value)

    @computed_field
    @property
    def revision(self) -> int:
        return self.mac.revision

    @computed_field
    @property
    def public_key(self) -> str | None:
        return self.mac.public_key


class FarmState(BaseModel):
    model_config = ConfigDict(frozen=True)

    macs: list[FarmStateMac]


class GateRequest(BaseModel):
    model_config = ConfigDict(frozen=True)

    original_uri: str
    method: str
    session_cookie: str | None
    origin: str | None
    upgrade: str | None
    client_address: str

    @property
    def socket(self) -> bool:
        return (self.upgrade or "").lower() == farm_constants().websocket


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
