# Copyright (C) 2026 jpkrajewski

from datetime import UTC, datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, SecretStr

from ofmhelpers.db.documents.farm_macs import MacHealth


class MacStatus(StrEnum):
    PENDING = "pending"
    ACTIVE = "active"
    REVOKED = "revoked"


class TransportKind(StrEnum):
    SSH = "ssh"
    FRP = "frp"
    WIREGUARD = "wireguard"


class Mac(BaseModel):
    model_config = ConfigDict(frozen=True, from_attributes=True)

    id: str
    name: str
    status: MacStatus
    seq: int
    transport: TransportKind
    public_key: str | None
    revision: int
    created_at: datetime
    enrolled_at: datetime | None
    revoked_at: datetime | None
    last_seen_at: datetime | None
    health: MacHealth | None

    def online(self, now: datetime, within_s: int) -> bool:
        if self.last_seen_at is None or self.status != MacStatus.ACTIVE:
            return False
        return (now - self.last_seen_at).total_seconds() < within_s


class MacIdentity(BaseModel):
    model_config = ConfigDict(frozen=True, from_attributes=True)

    mac_id: str = Field(validation_alias="id")
    seq: int
    public_key: str | None
    status: MacStatus
    revision: int
    revoked_at: datetime | None

    def parts(self) -> list[str]:
        revoked = self.revoked_at.astimezone(UTC).isoformat() if self.revoked_at else ""
        return [
            self.mac_id,
            str(self.seq),
            self.public_key or "",
            self.status.value,
            str(self.revision),
            revoked,
        ]


class MacListing(BaseModel):
    model_config = ConfigDict(frozen=True)

    mac: Mac
    tampered: bool


class PollTarget(BaseModel):
    model_config = ConfigDict(frozen=True)

    mac: Mac
    ticket_key: SecretStr


class MacGate(BaseModel):
    model_config = ConfigDict(frozen=True, from_attributes=True)

    id: str
    status: MacStatus
    ticket_key: SecretStr


class NewMac(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    transport: TransportKind
    ticket_key: SecretStr
    code_hash: str
    code_expires_at: datetime


class Enrolment(BaseModel):
    model_config = ConfigDict(frozen=True)

    code_hash: str
    transport: TransportKind
    public_key: str | None
    now: datetime


class Enrolled(BaseModel):
    model_config = ConfigDict(frozen=True)

    mac: Mac
    ticket_key: SecretStr
