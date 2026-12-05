# Copyright (C) 2026 jpkrajewski

from pydantic import BaseModel


class ManifestEntry(BaseModel):
    kind: str = "new"
    path: str = ""
