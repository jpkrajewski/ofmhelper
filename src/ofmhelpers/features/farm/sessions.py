# Copyright (C) 2026 jpkrajewski

import logging
from datetime import UTC, datetime, timedelta
from urllib.parse import quote

from pydantic import SecretStr

from ofmhelpers.config import settings
from ofmhelpers.db.farm_macs.schema import MacStatus
from ofmhelpers.db.farm_sessions.schema import NewHandoff, NewSession
from ofmhelpers.features.farm.constants import farm_constants
from ofmhelpers.features.farm.schema import StartedSession
from ofmhelpers.features.farm.tokens import keyed_hash, new_secret
from ofmhelpers.features.refusals import NotFoundError
lazy from ofmhelpers.db.farm_macs.repository import FarmMacRepository
lazy from ofmhelpers.db.farm_sessions.repository import FarmSessionRepository
lazy from ofmhelpers.features.farm.admins import AdminDirectory

logger = logging.getLogger(__name__)


class FarmSessions:
    def __init__(
        self,
        sessions: FarmSessionRepository,
        macs: FarmMacRepository,
        admins: AdminDirectory,
    ) -> None:
        self._sessions = sessions
        self._macs = macs
        self._admins = admins

    def handoff_url(self, user_id: int, mac_id: str) -> str:
        mac = self._macs.get(mac_id)
        if mac is None or mac.status != MacStatus.ACTIVE:
            msg = "No such active Mac"
            raise NotFoundError(msg)
        code = new_secret(farm_constants().token_bytes)
        expires = datetime.now(UTC) + timedelta(seconds=settings.farm.handoff_ttl_s)
        self._sessions.add_handoff(
            NewHandoff(
                code_hash=keyed_hash(code),
                user_id=user_id,
                mac_id=mac_id,
                expires_at=expires,
            ),
        )
        path = farm_constants().handoff_path
        return f"https://{settings.farm.host}{path}?code={quote(code)}"

    def start(
        self,
        code: str,
        client_address: str,
        user_agent: str,
    ) -> StartedSession | None:
        constants = farm_constants()
        cookie = new_secret(constants.session_id_bytes)
        now = datetime.now(UTC)
        handoff = self._sessions.burn(keyed_hash(code), now)
        if handoff is None:
            logger.warning("farm: a handoff code was refused (unknown, used or late)")
            return None
        admin = self._admins.admin(handoff.user_id)
        if admin is None:
            logger.warning(
                "farm: handoff of user %s refused: not an admin",
                handoff.user_id,
            )
            return None
        self._sessions.add_session(
            NewSession(
                id_hash=keyed_hash(cookie),
                user_id=handoff.user_id,
                credential_stamp=admin.credential_stamp,
                client_address=client_address,
                user_agent=user_agent[: constants.user_agent_max],
                expires_at=now + timedelta(seconds=settings.farm.session_absolute_s),
            ),
        )
        return StartedSession(
            cookie=SecretStr(cookie),
            mac_id=handoff.mac_id,
            max_age_s=settings.farm.session_absolute_s,
        )
