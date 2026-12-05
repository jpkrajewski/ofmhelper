# Copyright (C) 2026 jpkrajewski


from pydantic import BaseModel

from ofmhelpers.integrations.instagram.constants import instagram_constants
from ofmhelpers.integrations.instagram.models import LoginTokens


class ReelsPage(BaseModel):
    profile_id: str | None
    lsd: str


def _lsd(html: str) -> str:
    found = instagram_constants().pages_lsd.search(html)
    return next((g for g in found.groups() if g), "") if found else ""


def reels_page(html: str) -> ReelsPage:
    found = instagram_constants().profile_id.search(html)
    return ReelsPage(profile_id=found.group(1) if found else None, lsd=_lsd(html))


def login_tokens(html: str, referer: str) -> LoginTokens | None:
    actor = instagram_constants().actor_id.search(html)
    dtsg = instagram_constants().dtsg.search(html)
    if actor is None or dtsg is None:
        return None
    return LoginTokens(
        actor_id=actor.group(1),
        fb_dtsg=dtsg.group(1),
        lsd=_lsd(html),
        referer=referer,
    )


def is_profile_page(html: str) -> bool | None:
    found = instagram_constants().page_id.search(html)
    if found is None:
        return None
    return {"profilePage": True, "httpErrorPage": False}.get(found.group(1))


def crawler_sees_a_profile(html: str) -> bool:
    return instagram_constants().og_profile in html
