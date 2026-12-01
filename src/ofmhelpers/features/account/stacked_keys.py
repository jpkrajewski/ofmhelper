# Copyright (C) 2026 jpkrajewski

from typing import override

from ofmhelpers.config import settings
from ofmhelpers.db.users import store as users
from ofmhelpers.integrations.stacked.source import KeyRing

SLOT = "stacked"


class StackedKeys(KeyRing):
    @override
    def keys(self) -> list[str]:
        found = [k.key for k in settings.stacked.api_keys]
        found += users.keys_in_slot(SLOT)
        return list(dict.fromkeys(found))
