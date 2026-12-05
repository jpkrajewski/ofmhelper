# Copyright (C) 2026 jpkrajewski

from datetime import datetime

from pydantic import BaseModel

from ofmhelpers.db.documents.phone_revisions import PhoneSnapshot


class PhoneRevision(BaseModel):
    id: int
    created_at: datetime
    change: str
    phones: int
    accounts: int


class PhoneState(BaseModel):
    user_id: int
    taken_at: datetime
    change: str
    snapshot: PhoneSnapshot


class PhoneDump(BaseModel):
    taken_at: datetime
    newest: int
    states: list[PhoneState]


class DumpWritten(BaseModel):
    path: str | None
    revisions: int = 0
    owners: int = 0


class DumpLoaded(BaseModel):
    revisions: list[int]
