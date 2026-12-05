# Copyright (C) 2026 jpkrajewski

lazy from datetime import datetime

from sqlalchemy import delete, insert, or_, update

from ofmhelpers.db.farm_sessions.schema import (
    FarmSession,
    Handoff,
    NewHandoff,
    NewSession,
)
from ofmhelpers.db.models import FarmHandoffRow, FarmSessionRow
from ofmhelpers.db.session import session_scope


class FarmSessionRepository:
    def add_handoff(self, new: NewHandoff) -> None:
        with session_scope() as s:
            s.execute(insert(FarmHandoffRow).values(new.model_dump()))

    def burn(self, code_hash: str, now: datetime) -> Handoff | None:
        handoff = FarmHandoffRow
        with session_scope() as s:
            found = s.execute(
                update(handoff)
                .where(
                    handoff.code_hash == code_hash,
                    handoff.used_at.is_(None),
                    handoff.expires_at > now,
                )
                .values(used_at=now)
                .returning(handoff.user_id, handoff.mac_id),
            ).one_or_none()
            if found is None:
                return None
            return Handoff(user_id=found.user_id, mac_id=found.mac_id)

    def add_session(self, new: NewSession) -> None:
        with session_scope() as s:
            s.execute(insert(FarmSessionRow).values(new.model_dump()))

    def get(self, id_hash: str) -> FarmSession | None:
        with session_scope() as s:
            row = s.get(FarmSessionRow, id_hash)
            return FarmSession.model_validate(row) if row is not None else None

    def touch(self, id_hash: str, now: datetime) -> None:
        row = FarmSessionRow
        with session_scope() as s:
            s.execute(
                update(row).where(row.id_hash == id_hash).values(last_seen_at=now),
            )

    def revoke(self, id_hash: str, now: datetime) -> None:
        row = FarmSessionRow
        with session_scope() as s:
            s.execute(
                update(row)
                .where(row.id_hash == id_hash, row.revoked_at.is_(None))
                .values(revoked_at=now),
            )

    def remove_ended(self, before: datetime) -> int:
        session = FarmSessionRow
        handoff = FarmHandoffRow
        with session_scope() as s:
            ended = s.execute(
                delete(session)
                .where(or_(session.expires_at < before, session.revoked_at < before))
                .returning(session.id_hash),
            )
            spent = s.execute(
                delete(handoff)
                .where(handoff.expires_at < before)
                .returning(handoff.code_hash),
            )
            return len(ended.all()) + len(spent.all())
