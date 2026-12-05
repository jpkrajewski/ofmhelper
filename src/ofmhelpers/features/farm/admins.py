# Copyright (C) 2026 jpkrajewski

from abc import ABC, abstractmethod
from typing import override

from ofmhelpers.db.users import store as users
from ofmhelpers.features.farm.schema import AdminInfo


class AdminDirectory(ABC):
    @abstractmethod
    def admin(self, user_id: int) -> AdminInfo | None: ...


class StoredAdmins(AdminDirectory):
    @override
    def admin(self, user_id: int) -> AdminInfo | None:
        user = users.get_user_uncached(user_id)
        if user is None or not user.active or not user.is_admin:
            return None
        return AdminInfo(
            user_id=user.id,
            email=user.email,
            name=user.label,
            credential_stamp=user.credential_stamp,
            sessions_ended_at=user.sessions_ended_at,
        )
