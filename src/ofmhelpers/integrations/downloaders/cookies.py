# Copyright (C) 2026 jpkrajewski

lazy from collections.abc import Sequence
lazy from http.cookiejar import Cookie

from ofmhelpers.integrations.cookie_jar import load_jar
from ofmhelpers.integrations.downloaders.constants import downloaders_constants
from ofmhelpers.integrations.downloaders.models import (
    CookieJarSummary,
    CookieSite,
    SiteCookies,
)
from ofmhelpers.integrations.errors import CookieFileError


def _is_instagram(domain: str) -> bool:
    host = domain.lstrip(".").lower()
    return host == downloaders_constants().instagram or host.endswith(
        f".{downloaders_constants().instagram}",
    )


def _site(site: CookieSite, found: list[Cookie]) -> SiteCookies:
    mine = []
    for found_item in found:
        if site.owns(found_item.domain):
            mine.append(found_item)
    login = next((c for c in mine if c.name == site.login), None)
    unique_names = set()
    for mine_item in mine:
        unique_names.add(mine_item.name)
    return SiteCookies(
        key=site.key,
        label=site.label,
        icon_url=site.icon_url,
        names=sorted(unique_names),
        logged_in=login is not None,
        expires_at=float(login.expires) if login and login.expires else None,
    )


def summarize(cookies: str, sites: Sequence[CookieSite] = ()) -> CookieJarSummary:
    jar = load_jar(cookies)
    found = list(jar)
    if not found:
        msg = "That cookies.txt holds no cookies: export it while logged in"
        raise CookieFileError(msg)
    login = next(
        (
            c
            for c in found
            if c.name == downloaders_constants().instagram_login
            and _is_instagram(c.domain)
        ),
        None,
    )
    unique_lower_results = set()
    for found_item in found:
        unique_lower_results.add(found_item.domain.lstrip(".").lower())
    sites_2 = []
    for site in sites:
        sites_2.append(_site(site, found))
    return CookieJarSummary(
        cookies=len(found),
        domains=sorted(unique_lower_results),
        instagram_login=login is not None,
        instagram_expires_at=float(login.expires) if login and login.expires else None,
        sites=sites_2,
        other=sum(1 for c in found if not any(s.owns(c.domain) for s in sites)),
    )
