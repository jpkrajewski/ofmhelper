# Copyright (C) 2026 jpkrajewski

import logging
lazy from datetime import datetime

from pydantic import SecretStr
from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import undefer

from ofmhelpers.db.farm_macs.constants import farm_macs_constants
from ofmhelpers.db.farm_macs.errors import DuplicateKeyError, NoFreeSeqError
from ofmhelpers.db.farm_macs.schema import (
    Enrolled,
    Enrolment,
    Mac,
    MacGate,
    MacIdentity,
    MacListing,
    MacStatus,
    NewMac,
    PollTarget,
)
from ofmhelpers.db.models import FarmEnrollCodeRow, FarmMacRow
from ofmhelpers.db.session import session_scope
lazy from ofmhelpers.db.documents.farm_macs import MacHealth
lazy from ofmhelpers.db.farm_keys.secret import FarmSecret

logger = logging.getLogger(__name__)


def _first_free(taken: set[int]) -> int | None:
    for seq in range(1, farm_macs_constants().seq_max + 1):
        if seq not in taken:
            return seq
    return None


def _identity(row: FarmMacRow) -> MacIdentity:
    return MacIdentity.model_validate(row, from_attributes=True)


class FarmMacRepository:
    def __init__(self, secret: FarmSecret) -> None:
        self._secret = secret

    def _sign(self, row: FarmMacRow) -> None:
        row.identity_sig = self._secret.sign_identity(_identity(row).parts())

    def _verified(self, row: FarmMacRow) -> bool:
        return self._secret.identity_valid(_identity(row).parts(), row.identity_sig)

    def _trusted(self, row: FarmMacRow) -> bool:
        valid = self._verified(row)
        if not valid:
            logger.error(
                "farm: %s identity signature does not match its row: row ignored",
                row.id,
            )
        return valid

    def add(self, new: NewMac) -> Mac:
        constants = farm_macs_constants()
        for attempt in range(constants.seq_tries):
            try:
                return self._insert(new)
            except IntegrityError:
                logger.warning(
                    "farm: Mac number taken by a parallel add, attempt %s",
                    attempt + 1,
                    exc_info=True,
                )
        msg = "No free Mac number: 250 Macs exist, or adds keep colliding"
        raise NoFreeSeqError(msg)

    def _insert(self, new: NewMac) -> Mac:
        constants = farm_macs_constants()
        with session_scope() as s:
            taken = set(s.scalars(select(FarmMacRow.seq)).all())
            seq = _first_free(taken)
            if seq is None:
                msg = "No free Mac number"
                raise NoFreeSeqError(msg)
            row = FarmMacRow(
                id=constants.id_format.format(seq=seq),
                name=new.name,
                status=MacStatus.PENDING,
                seq=seq,
                transport=new.transport,
                revision=0,
                ticket_key=new.ticket_key.get_secret_value(),
            )
            self._sign(row)
            s.add(row)
            s.flush()
            s.add(
                FarmEnrollCodeRow(
                    code_hash=new.code_hash,
                    mac_id=row.id,
                    expires_at=new.code_expires_at,
                ),
            )
            s.flush()
            s.refresh(row)
            return Mac.model_validate(row)

    def redeem(self, enrolment: Enrolment) -> Enrolled | None:
        code = FarmEnrollCodeRow
        with session_scope() as s:
            mac_id = s.execute(
                update(code)
                .where(
                    code.code_hash == enrolment.code_hash,
                    code.used_at.is_(None),
                    code.expires_at > enrolment.now,
                )
                .values(used_at=enrolment.now)
                .returning(code.mac_id),
            ).scalar_one_or_none()
            if mac_id is None:
                return None
            row = s.get(FarmMacRow, mac_id, with_for_update=True)
            if (
                row is None
                or not self._trusted(row)
                or row.status != MacStatus.PENDING
                or row.transport != enrolment.transport
            ):
                return None
            row.status = MacStatus.ACTIVE
            row.enrolled_at = enrolment.now
            row.public_key = enrolment.public_key
            row.revision += 1
            self._sign(row)
            try:
                s.flush()
            except IntegrityError as exc:
                msg = "That public key already belongs to another Mac"
                raise DuplicateKeyError(msg) from exc
            s.refresh(row)
            return Enrolled(
                mac=Mac.model_validate(row),
                ticket_key=SecretStr(row.ticket_key),
            )

    def get(self, mac_id: str) -> Mac | None:
        with session_scope() as s:
            row = s.get(FarmMacRow, mac_id)
            if row is None or not self._trusted(row):
                return None
            return Mac.model_validate(row)

    def gate(self, mac_id: str) -> MacGate | None:
        with session_scope() as s:
            row = s.get(FarmMacRow, mac_id)
            if row is None or not self._trusted(row):
                return None
            return MacGate(
                id=row.id,
                status=MacStatus(row.status),
                ticket_key=SecretStr(row.ticket_key),
            )

    def listed(self) -> list[Mac]:
        macs: list[Mac] = []
        for listing in self.all_listed():
            if not listing.tampered:
                macs.append(listing.mac)
        return macs

    def all_listed(self) -> list[MacListing]:
        with session_scope() as s:
            rows = s.scalars(select(FarmMacRow).order_by(FarmMacRow.seq)).all()
            listings: list[MacListing] = []
            for row in rows:
                listings.append(
                    MacListing(
                        mac=Mac.model_validate(row),
                        tampered=not self._trusted(row),
                    ),
                )
            return listings

    def pollable(self) -> list[PollTarget]:
        with session_scope() as s:
            rows = s.scalars(
                select(FarmMacRow)
                .options(undefer(FarmMacRow.ticket_key))
                .where(FarmMacRow.status == MacStatus.ACTIVE)
                .order_by(FarmMacRow.seq),
            ).all()
            targets: list[PollTarget] = []
            for row in rows:
                if self._trusted(row):
                    targets.append(
                        PollTarget(
                            mac=Mac.model_validate(row),
                            ticket_key=SecretStr(row.ticket_key),
                        ),
                    )
            return targets

    def revoke(self, mac_id: str, now: datetime) -> Mac | None:
        with session_scope() as s:
            row = s.get(FarmMacRow, mac_id, with_for_update=True)
            if row is None:
                return None
            trusted = self._verified(row)
            if trusted and row.status == MacStatus.REVOKED:
                return None
            if not trusted:
                logger.error("farm: %s revoked although its row was tampered", mac_id)
            row.status = MacStatus.REVOKED
            row.revoked_at = now
            row.public_key = None
            row.revision += 1
            self._sign(row)
            s.flush()
            logger.info("farm: %s revoked at revision %s", mac_id, row.revision)
            return Mac.model_validate(row)

    def rename(self, mac_id: str, name: str) -> Mac | None:
        with session_scope() as s:
            row = s.get(FarmMacRow, mac_id)
            if row is None or not self._trusted(row):
                return None
            row.name = name
            s.flush()
            return Mac.model_validate(row)

    def record_health(
        self,
        mac_id: str,
        health: MacHealth,
        seen_at: datetime | None,
    ) -> None:
        mac = FarmMacRow
        statement = (
            update(mac)
            .where(mac.id == mac_id, mac.status == MacStatus.ACTIVE)
            .values(health=health)
        )
        if seen_at is not None:
            statement = statement.values(last_seen_at=seen_at)
        with session_scope() as s:
            s.execute(statement)

    def remove_spent_codes(self, before: datetime) -> int:
        code = FarmEnrollCodeRow
        with session_scope() as s:
            gone = s.execute(
                delete(code).where(code.expires_at < before).returning(code.code_hash),
            )
            return len(gone.all())
