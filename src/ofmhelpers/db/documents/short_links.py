# Copyright (C) 2026 jpkrajewski

from pydantic import BaseModel


class Usage(BaseModel):
    used: int
    limit: int | None
    active: int | None = None
    active_limit: int | None = None

    @property
    def full(self) -> bool:
        return self.limit is not None and self.used >= self.limit

    @property
    def room(self) -> int | None:
        free: list[int] = []
        for limit, used in ((self.limit, self.used), (self.active_limit, self.active)):
            if limit is not None and used is not None:
                free.append(limit - used)
        return max(min(free), 0) if free else None
