# Copyright (C) 2026 jpkrajewski

from pydantic import BaseModel

from ofmhelpers.config import settings
from ofmhelpers.features.legal.constants import legal_constants
from ofmhelpers.integrations.signin.google import DRIVE_SCOPES as SCOPES


class PageView(BaseModel):
    updated: str
    contact_email: str
    telegram: str
    drive_scopes: tuple[str, ...]


def page_view() -> PageView:
    return PageView(
        updated=legal_constants().updated,
        contact_email=settings.web.contact_email,
        telegram=legal_constants().telegram,
        drive_scopes=SCOPES,
    )
