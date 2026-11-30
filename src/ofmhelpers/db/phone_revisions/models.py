# Copyright (C) 2026 jpkrajewski

from datetime import datetime

from pydantic import BaseModel

from ofmhelpers.db.devices.models import Device


class RevisionPhones(BaseModel):
    taken_at: datetime
    devices: list[Device]
