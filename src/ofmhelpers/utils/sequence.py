# Copyright (C) 2026 jpkrajewski

import threading


class IdSequence:
    def __init__(self) -> None:
        self._last = 0
        self._lock = threading.Lock()

    def take(self) -> int:
        with self._lock:
            self._last += 1
            return self._last
