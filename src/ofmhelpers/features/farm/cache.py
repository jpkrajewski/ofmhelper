# Copyright (C) 2026 jpkrajewski

import time
from collections import OrderedDict
from threading import Lock

from pydantic import BaseModel, ConfigDict


class Held[ValueT](BaseModel):
    model_config = ConfigDict(frozen=True, arbitrary_types_allowed=True)

    value: ValueT


class Entry[ValueT](BaseModel):
    model_config = ConfigDict(frozen=True, arbitrary_types_allowed=True)

    held: Held[ValueT]
    stored_at: float


class TtlCache[ValueT]:
    def __init__(self, size: int) -> None:
        self._size = size
        self._lock = Lock()
        self._entries: OrderedDict[str, Entry[ValueT]] = OrderedDict()

    def get(self, key: str, ttl_s: float) -> Held[ValueT] | None:
        with self._lock:
            entry = self._entries.get(key)
            if entry is None:
                return None
            if time.monotonic() - entry.stored_at >= ttl_s:
                del self._entries[key]
                return None
            self._entries.move_to_end(key)
            return entry.held

    def put(self, key: str, value: ValueT) -> None:
        with self._lock:
            self._entries[key] = Entry(
                held=Held(value=value),
                stored_at=time.monotonic(),
            )
            self._entries.move_to_end(key)
            while len(self._entries) > self._size:
                self._entries.popitem(last=False)

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()

    def forget(self, key: str) -> None:
        with self._lock:
            self._entries.pop(key, None)
