# Copyright (C) 2026 jpkrajewski

from pydantic import TypeAdapter
from sqlalchemy import TextClause, bindparam, text
from sqlalchemy.dialects.postgresql import JSONB
lazy from sqlalchemy.sql.selectable import TextualSelect

from ofmhelpers.db.cached_repository import CachedRepository
from ofmhelpers.db.devices.models import (
    Device,
    DeviceLogin,
    LoginSecrets,
    attach_logins,
    unlinked,
)
from ofmhelpers.db.encrypted import EncryptedText
from ofmhelpers.db.phone_revisions.models import RevisionPhones
from ofmhelpers.db.phone_revisions.schema import PhoneRevision, PhoneState
from ofmhelpers.db.session import session_scope

_LIST = text(
    """
    SELECT id, created_at, change,
           jsonb_array_length(snapshot->'devices') AS phones,
           jsonb_array_length(snapshot->'logins') AS accounts
    FROM phone_revisions
    WHERE user_id = :owner
    ORDER BY created_at DESC, id DESC
    LIMIT :limit
    """,
)

_OWN_SNAPSHOT = text(
    """
    SELECT created_at, phone_snapshot_current(snapshot) AS snapshot
    FROM phone_revisions
    WHERE id = :revision AND user_id = :owner
    """,
)

_SNAPSHOT_DEVICES = text(
    """
    SELECT r.id, r.user_id, r.label, r.model_id, r.color_id,
           coalesce(r.custom_model, '') AS custom_model,
           coalesce(r.owner, '') AS owner,
           coalesce(r.phone_number, '') AS phone_number,
           coalesce(r.notes, '') AS notes,
           r.retired_at,
           coalesce(extract(epoch FROM r.created_at), 0)::float AS added_at,
           coalesce(extract(epoch FROM r.updated_at), 0)::float AS updated_at
    FROM jsonb_populate_recordset(NULL::devices, :snapshot -> 'devices') r
    ORDER BY r.label, r.id
    """,
).bindparams(bindparam("snapshot", type_=JSONB))

_SNAPSHOT_LOGINS = text(
    """
    SELECT r.id, r.service, coalesce(r.provider, '') AS provider, r.username,
           coalesce(r.notes, '') AS notes,
           coalesce(extract(epoch FROM r.updated_at), 0)::float AS updated_at,
           coalesce(r.password, '') <> '' AS has_password,
           coalesce(r.backup_codes, '') <> '' AS has_codes,
           r.created_with_phone_number
    FROM jsonb_populate_recordset(NULL::logins, :snapshot -> 'logins') r
    WHERE r.archived_at IS NULL
    """,
).bindparams(bindparam("snapshot", type_=JSONB))

_SNAPSHOT_LOGINS_WITH_SECRETS = (
    text(
        """
        SELECT r.id, r.service, coalesce(r.provider, '') AS provider, r.username,
               coalesce(r.notes, '') AS notes,
               coalesce(extract(epoch FROM r.updated_at), 0)::float AS updated_at,
               coalesce(r.password, '') <> '' AS has_password,
               coalesce(r.backup_codes, '') <> '' AS has_codes,
               coalesce(r.password, '') AS password,
               coalesce(r.backup_codes, '') AS backup_codes,
               r.created_with_phone_number
        FROM jsonb_populate_recordset(NULL::logins, :snapshot -> 'logins') r
        WHERE r.archived_at IS NULL
        """,
    )
    .bindparams(bindparam("snapshot", type_=JSONB))
    .columns(password=EncryptedText(), backup_codes=EncryptedText())
)

_SNAPSHOT_SECRET = (
    text(
        """
        SELECT coalesce(r.password, '') AS password,
               coalesce(r.backup_codes, '') AS backup_codes
        FROM jsonb_populate_recordset(NULL::logins, :snapshot -> 'logins') r
        WHERE r.id = :login AND r.archived_at IS NULL
        """,
    )
    .bindparams(bindparam("snapshot", type_=JSONB))
    .columns(password=EncryptedText(), backup_codes=EncryptedText())
)

_SNAPSHOT_LINKS = text(
    """
    SELECT r.device_id, r.login_id
    FROM jsonb_populate_recordset(NULL::device_logins, :snapshot -> 'device_logins') r
    ORDER BY r.created_at, r.login_id
    """,
).bindparams(bindparam("snapshot", type_=JSONB))

_HISTORY = text(
    """
    SELECT id AS revision, user_id, created_at AS taken_at, change, snapshot
    FROM phone_revisions
    ORDER BY id
    """,
)

_NEWEST = text("SELECT max(id) FROM phone_revisions")

_LOAD = text(
    """
    INSERT INTO phone_revisions (user_id, created_at, txid, change, snapshot)
    SELECT :owner, :taken_at, txid_current(), :change, :snapshot
    WHERE NOT EXISTS (
        SELECT 1 FROM phone_revisions
        WHERE user_id = :owner AND created_at = :taken_at AND change = :change)
    RETURNING id
    """,
).bindparams(bindparam("snapshot", type_=JSONB))


class PhoneRevisionRepository(CachedRepository):
    cache_namespace = "device"

    def page(self, owner: int, limit: int) -> list[PhoneRevision]:
        with session_scope() as s:
            rows = s.execute(_LIST, {"owner": owner, "limit": limit}).mappings()
            model_validate_results: list[PhoneRevision] = []
            for row_item in rows:
                model_validate_results.append(
                    PhoneRevision.model_validate(dict(row_item)),
                )
            return model_validate_results

    def phones(self, revision_id: int, owner: int) -> RevisionPhones | None:
        return self._phones(revision_id, owner, _SNAPSHOT_LOGINS)

    def phones_with_secrets(
        self,
        revision_id: int,
        owner: int,
    ) -> RevisionPhones | None:
        return self._phones(revision_id, owner, _SNAPSHOT_LOGINS_WITH_SECRETS)

    def secrets(
        self,
        revision_id: int,
        login_id: int,
        owner: int,
    ) -> LoginSecrets | None:
        with session_scope() as s:
            own = s.execute(
                _OWN_SNAPSHOT,
                {"revision": revision_id, "owner": owner},
            ).first()
            if own is None:
                return None
            row = s.execute(
                _SNAPSHOT_SECRET,
                {"snapshot": own.snapshot, "login": login_id},
            ).first()
            if row is None:
                return None
            return LoginSecrets.model_validate(row, from_attributes=True)

    def _phones(
        self,
        revision_id: int,
        owner: int,
        logins_query: TextClause | TextualSelect,
    ) -> RevisionPhones | None:
        with session_scope() as s:
            own = s.execute(
                _OWN_SNAPSHOT,
                {"revision": revision_id, "owner": owner},
            ).first()
            if own is None:
                return None
            snapshot = {"snapshot": own.snapshot}
            devices = TypeAdapter(list[Device]).validate_python(
                s.execute(_SNAPSHOT_DEVICES, snapshot).all(),
                from_attributes=True,
            )
            logins: dict[int, DeviceLogin] = {}
            for row in s.execute(logins_query, snapshot):
                logins[row.id] = DeviceLogin.model_validate(row, from_attributes=True)
            links: list[tuple[int, int]] = list(
                s.execute(_SNAPSHOT_LINKS, snapshot).tuples(),
            )
            attached = attach_logins(devices, logins, links)
            return RevisionPhones(
                taken_at=own.created_at,
                devices=attached,
                phoneless=unlinked(attached, logins),
            )

    def history(self) -> list[PhoneState]:
        with session_scope() as s:
            rows = s.execute(_HISTORY).mappings()
            model_validate_results: list[PhoneState] = []
            for row_item in rows:
                model_validate_results.append(PhoneState.model_validate(dict(row_item)))
            return model_validate_results

    def newest_id(self) -> int:
        with session_scope() as s:
            return s.execute(_NEWEST).scalar_one() or 0

    def load(self, state: PhoneState) -> int | None:
        with session_scope() as s:
            row = s.execute(
                _LOAD,
                {
                    "owner": state.user_id,
                    "taken_at": state.taken_at,
                    "change": state.change,
                    "snapshot": state.snapshot,
                },
            ).first()
            return row.id if row is not None else None
