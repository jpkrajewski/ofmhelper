# Copyright (C) 2026 jpkrajewski

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class StoredRow(BaseModel):
    model_config = ConfigDict(extra="forbid")


class RowStamps(StoredRow):
    created_at: datetime
    created_by: int | None
    updated_at: datetime
    updated_by: int | None


class FirstShapeStamps(StoredRow):
    updated_at: float


class DeviceFields(StoredRow):
    id: int
    user_id: int
    label: str
    model_id: str | None
    color_id: str | None
    custom_model: str
    owner: str
    phone_number: str
    notes: str
    retired_at: float | None


class SnapshotDevice(DeviceFields, RowStamps):
    pass


class FirstShapeDevice(DeviceFields, FirstShapeStamps):
    added_at: float


class LoginFields(StoredRow):
    id: int
    user_id: int
    service: str
    provider: str
    username: str
    password: str
    backup_codes: str
    notes: str
    archived_at: float | None


class SnapshotLogin(LoginFields, RowStamps):
    created_with_phone_number: str | None = None


class FirstShapeLogin(LoginFields, FirstShapeStamps):
    added_at: float


class LinkFields(StoredRow):
    device_id: int
    login_id: int


class SnapshotLink(LinkFields, RowStamps):
    pass


class FirstShapeLink(LinkFields):
    linked_at: float


class PhoneSnapshot(StoredRow):
    devices: list[SnapshotDevice | FirstShapeDevice] = Field(default_factory=list)
    logins: list[SnapshotLogin | FirstShapeLogin] = Field(default_factory=list)
    device_logins: list[SnapshotLink | FirstShapeLink] = Field(default_factory=list)
