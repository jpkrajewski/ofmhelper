# Copyright (C) 2026 jpkrajewski

import logging

from ofmhelpers.db.cookies import store as cookies
from ofmhelpers.db.cookies.schema import SavedCookies
from ofmhelpers.db.devices.catalog import cookie_sites
from ofmhelpers.integrations.downloaders.cookies import summarize
from ofmhelpers.integrations.errors import CookieFileError

logger = logging.getLogger(__name__)


def saved(user_id: int) -> SavedCookies | None:
    found = cookies.stored(user_id)
    if found is None:
        return None
    try:
        summary = summarize(found.cookies.get_secret_value(), cookie_sites())
    except CookieFileError:
        logger.warning(
            "stored cookies of user %s are not readable",
            user_id,
            exc_info=True,
        )
        return None
    return SavedCookies(
        file_name=found.file_name,
        uploaded_at=found.uploaded_at,
        summary=summary,
    )
