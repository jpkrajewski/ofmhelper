# Copyright (C) 2026 jpkrajewski

import logging
import threading
import time

from ofmhelpers.config import settings
lazy from ofmhelpers.features.farm.cleanup import FarmCleanup
lazy from ofmhelpers.features.farm.health import HealthPoller

logger = logging.getLogger(__name__)


class HealthLoop:
    def __init__(
        self,
        poller: HealthPoller,
        cleanup: FarmCleanup,
    ) -> None:
        self._poller = poller
        self._cleanup = cleanup
        self._cleaned_at: float | None = None
        self._stop = threading.Event()
        self._thread = threading.Thread(
            target=self._run,
            name="farm-health",
            daemon=True,
        )

    def start(self) -> None:
        if settings.farm.enabled:
            self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def round(self) -> None:
        try:
            self._poller.poll_all()
        except Exception:
            logger.exception("farm: health round failed")
        if self._cleanup_due():
            try:
                self._cleanup.run()
            except Exception:
                logger.exception("farm: cleanup failed")

    def _cleanup_due(self) -> bool:
        now = time.monotonic()
        due = (
            self._cleaned_at is None
            or now - self._cleaned_at >= settings.farm.cleanup_sweep_s
        )
        if due:
            self._cleaned_at = now
        return due

    def _run(self) -> None:
        while not self._stop.is_set():
            self.round()
            self._stop.wait(settings.farm.health_interval_s)
