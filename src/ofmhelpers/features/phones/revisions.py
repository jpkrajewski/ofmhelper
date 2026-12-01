# Copyright (C) 2026 jpkrajewski

from zoneinfo import ZoneInfo

from ofmhelpers.config import settings
from ofmhelpers.db.devices.models import phoneless_rows
from ofmhelpers.db.phone_revisions import store
from ofmhelpers.features.phones.service import Workbook, reading_secrets, workbook_of
from ofmhelpers.features.refusals import found_or_refused
lazy from ofmhelpers.db.devices.models import LoginSecrets
lazy from ofmhelpers.db.phone_revisions.models import RevisionPhones
lazy from ofmhelpers.db.phone_revisions.schema import PhoneRevision


class Revisions:
    def __init__(self, *, scope: int) -> None:
        self.scope = scope

    def listed(self) -> list[PhoneRevision]:
        return store.page(self.scope, settings.vault.history_limit)


class Revision:
    def __init__(self, *, scope: int, revision_id: int) -> None:
        self.scope = scope
        self.revision_id = revision_id

    def view(self, zone_name: str) -> RevisionPhones:
        found = found_or_refused(
            store.phones(self.revision_id, self.scope),
            "No such revision",
        )
        found.taken_at = found.taken_at.astimezone(ZoneInfo(zone_name))
        return found

    @reading_secrets()
    def secret(self, login_id: int) -> LoginSecrets:
        return found_or_refused(
            store.secrets(self.revision_id, login_id, self.scope),
            "No such login in this revision",
        )

    @reading_secrets()
    def export(self, zone_name: str) -> Workbook:
        found = found_or_refused(
            store.phones_with_secrets(self.revision_id, self.scope),
            "No such revision",
        )
        taken_at = found.taken_at.astimezone(ZoneInfo(zone_name))
        rows = found.devices + phoneless_rows(found.phoneless, self.scope)
        return workbook_of(rows, f"phones-{taken_at:%Y-%m-%d-%H%M}.xlsx")
