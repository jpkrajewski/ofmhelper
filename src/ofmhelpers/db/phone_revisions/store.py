# Copyright (C) 2026 jpkrajewski

from functools import lru_cache

from ofmhelpers.db.phone_revisions.repository import PhoneRevisionRepository
lazy from ofmhelpers.db.devices.models import LoginSecrets
lazy from ofmhelpers.db.phone_revisions.models import RevisionPhones
lazy from ofmhelpers.db.phone_revisions.schema import PhoneRevision, PhoneState

__all__ = [
    "history",
    "load",
    "newest_id",
    "page",
    "phones",
    "phones_with_secrets",
    "secrets",
]


@lru_cache(maxsize=1)
def _repository() -> PhoneRevisionRepository:
    return PhoneRevisionRepository()


def page(owner: int, limit: int) -> list[PhoneRevision]:
    return _repository().page(owner, limit)


def phones(revision_id: int, owner: int) -> RevisionPhones | None:
    return _repository().phones(revision_id, owner)


def phones_with_secrets(revision_id: int, owner: int) -> RevisionPhones | None:
    return _repository().phones_with_secrets(revision_id, owner)


def secrets(revision_id: int, login_id: int, owner: int) -> LoginSecrets | None:
    return _repository().secrets(revision_id, login_id, owner)


def history() -> list[PhoneState]:
    return _repository().history()


def newest_id() -> int:
    return _repository().newest_id()


def load(state: PhoneState) -> int | None:
    return _repository().load(state)
