# Copyright (C) 2026 jpkrajewski

from pydantic import BaseModel, Field

from ofmhelpers.features.kinds import FileKind


class RefEntry(BaseModel):
    path: str
    name: str
    kind: FileKind
    mtime: float
    used_at: float | None = None


class RestorableRef(BaseModel):
    path: str
    job_id: str
    index: int


class MissingRefs(BaseModel):
    missing: list[str]
    restorable: list[RestorableRef] = Field(default_factory=list)


class StoredRef(BaseModel):
    digest: str
    path: str


class StoredRefs(BaseModel):
    stored: list[StoredRef]
