# Copyright (C) 2026 jpkrajewski

from datetime import datetime

from pydantic import BaseModel, ConfigDict


class NewHandoff(BaseModel):
    model_config = ConfigDict(frozen=True)

    code_hash: str
    user_id: int
    mac_id: str
    expires_at: datetime


class Handoff(BaseModel):
    model_config = ConfigDict(frozen=True)

    user_id: int
    mac_id: str


class NewSession(BaseModel):
    model_config = ConfigDict(frozen=True)

    id_hash: str
    user_id: int
    credential_stamp: str
    client_address: str
    user_agent: str
    expires_at: datetime


class FarmSession(BaseModel):
    model_config = ConfigDict(frozen=True, from_attributes=True)

    id_hash: str
    user_id: int
    credential_stamp: str
    created_at: datetime
    last_seen_at: datetime
    expires_at: datetime
    revoked_at: datetime | None
