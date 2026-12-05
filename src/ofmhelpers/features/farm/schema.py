# Copyright (C) 2026 jpkrajewski

from datetime import datetime
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr, computed_field

from ofmhelpers.db.farm_macs.schema import Mac
from ofmhelpers.features.farm.constants import farm_constants


class MacName(BaseModel):
    model_config = ConfigDict(frozen=True, str_strip_whitespace=True)

    name: Annotated[str, Field(min_length=1, max_length=80)]


class StateStatus(StrEnum):
    ACTIVE = "active"
    REVOKED = "revoked"


class TicketRole(StrEnum):
    ADMIN = "admin"
    MONITOR = "monitor"


class Identity(BaseModel):
    model_config = ConfigDict(frozen=True)

    email: str
    name: str


class MacTarget(BaseModel):
    model_config = ConfigDict(frozen=True)

    mac_id: str
    path: str


class WireGuardAnswer(BaseModel):
    model_config = ConfigDict(frozen=True)

    kind: Literal["wireguard"] = "wireguard"
    address: str
    listen_ip: str
    server_public_key: str
    endpoint: str
    allowed_ips: str
    keepalive: int


class EnrolResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    mac_id: str
    ticket_key: str
    gateway: str
    transport: Annotated[WireGuardAnswer, Field(discriminator="kind")]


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


class SeatWindow(BaseModel):
    model_config = ConfigDict(frozen=True, from_attributes=True)

    created_at: datetime
    last_seen_at: datetime
    expires_at: datetime


class Seat(BaseModel):
    model_config = ConfigDict(frozen=True)

    id_hash: str
    valid: bool
    admin: bool = False
    user_id: int = 0
    email: str = ""
    name: str = ""
    window: SeatWindow | None = None


class AdminInfo(BaseModel):
    model_config = ConfigDict(frozen=True)

    user_id: int
    email: str
    name: str
    credential_stamp: str
    sessions_ended_at: float | None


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


class GateAnswer(BaseModel):
    model_config = ConfigDict(frozen=True)

    status: int
    upstream: str | None = None
    ticket: str | None = None
    user: str | None = None


class TicketClaims(BaseModel):
    model_config = ConfigDict(frozen=True)

    iss: str
    aud: str
    sub: str
    name: str
    role: TicketRole
    models: list[str]
    iat: int
    exp: int
    jti: str
    htm: str
    htu: str
    sid: str
    ip: str


class StartedSession(BaseModel):
    model_config = ConfigDict(frozen=True)

    cookie: SecretStr
    mac_id: str
    max_age_s: int


class HealthAnswer(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore")

    ok: bool
    iphones: int | None = None


class HttpReply(BaseModel):
    model_config = ConfigDict(frozen=True)

    status: int
    body: bytes
