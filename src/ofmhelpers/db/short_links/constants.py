# Copyright (C) 2026 jpkrajewski

from enum import StrEnum


class LinkProviderKey(StrEnum):
    SELF = "self"


class SlugScope(StrEnum):
    PROVIDER = "provider"
    DOMAIN = "domain"
