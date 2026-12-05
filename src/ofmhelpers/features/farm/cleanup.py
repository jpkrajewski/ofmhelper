# Copyright (C) 2026 jpkrajewski

import logging
from datetime import UTC, datetime, timedelta

from ofmhelpers.config import settings
lazy from ofmhelpers.db.farm_audit.repository import FarmAuditRepository
lazy from ofmhelpers.db.farm_macs.repository import FarmMacRepository
lazy from ofmhelpers.db.farm_sessions.repository import FarmSessionRepository

logger = logging.getLogger(__name__)


class FarmCleanup:
    def __init__(
        self,
        macs: FarmMacRepository,
        sessions: FarmSessionRepository,
        audit: FarmAuditRepository,
    ) -> None:
        self._macs = macs
        self._sessions = sessions
        self._audit = audit

    def run(self) -> int:
        now = datetime.now(UTC)
        keep = now - timedelta(days=settings.farm.audit_keep_days)
        gone = (
            self._macs.remove_spent_codes(now)
            + self._sessions.remove_ended(now - timedelta(days=1))
            + self._audit.remove_older(keep)
        )
        logger.info("farm cleanup removed %s old rows", gone)
        return gone
