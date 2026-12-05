# Copyright (C) 2026 jpkrajewski

from enum import StrEnum
from typing import Annotated

from pydantic import Field

from ofmhelpers.db.documents.distribution import ModelPreset
from ofmhelpers.db.documents.tracked_accounts import AccountMetrics, AccountProfile


class MaskedChange(StrEnum):
    SET = "set"
    CHANGED = "changed"


type AuditValue = Annotated[
    str
    | bool
    | int
    | float
    | None
    | ModelPreset
    | AccountProfile
    | AccountMetrics
    | list[str],
    Field(union_mode="left_to_right"),
]

type ChangedValue = tuple[AuditValue, AuditValue]

type AuditCell = Annotated[
    MaskedChange | ChangedValue | AuditValue,
    Field(union_mode="left_to_right"),
]
