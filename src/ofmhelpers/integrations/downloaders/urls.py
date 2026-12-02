# Copyright (C) 2026 jpkrajewski

import unicodedata
from urllib.parse import urlsplit

from ofmhelpers.integrations.downloaders.constants import downloaders_constants
from ofmhelpers.integrations.downloaders.errors import NotALinkError

_INVISIBLE: frozendict[str, str] = frozendict({"Cc": " ", "Cf": ""})


def _is_web_address(url: str) -> bool:
    try:
        parts = urlsplit(url)
    except ValueError:  # silent: not a web address
        return False
    return parts.scheme in {"http", "https"} and bool(parts.netloc)


def read_links(pasted: str) -> list[str]:
    links = []
    visible = "".join(
        _INVISIBLE.get(unicodedata.category(char), char) for char in pasted
    )
    for token in visible.split():
        link = token.rstrip(downloaders_constants().trailing)
        if not link:
            continue
        host = downloaders_constants().host_end.split(link, maxsplit=1)[0]
        named = downloaders_constants().tld.search(
            host,
        ) or downloaders_constants().ipv4.fullmatch(host)
        if ":" not in host and "@" not in host and named:
            link = f"https://{link}"
        if not _is_web_address(link):
            raise NotALinkError
        links.append(link)
    return links
