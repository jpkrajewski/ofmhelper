# Copyright (C) 2026 jpkrajewski

from pydantic import BaseModel, ConfigDict


class FarmAuditEntry(BaseModel):
    model_config = ConfigDict(frozen=True, from_attributes=True)

    user_email: str
    mac_id: str
    method: str
    path: str
    client_address: str
    websocket: bool
