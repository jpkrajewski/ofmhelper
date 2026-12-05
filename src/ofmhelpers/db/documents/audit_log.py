# Copyright (C) 2026 jpkrajewski

from enum import StrEnum
from typing import Annotated

from pydantic import Field, StrictBool, StrictFloat, StrictInt, StrictStr

from ofmhelpers.db.documents.distribution import ModelPreset
from ofmhelpers.db.documents.tracked_accounts import AccountMetrics, AccountProfile


class MaskedChange(StrEnum):
    SET = "set"
    CHANGED = "changed"


type AuditValue = Annotated[
    StrictStr
    | StrictBool
    | StrictInt
    | StrictFloat
    | ModelPreset
    | AccountProfile
    | AccountMetrics
    | list[str]
    | None,
    Field(union_mode="left_to_right"),
]

type ChangedValue = tuple[AuditValue, AuditValue]

type AuditCell = Annotated[
    MaskedChange | ChangedValue | AuditValue,
    Field(union_mode="left_to_right"),
]
