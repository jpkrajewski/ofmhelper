# Copyright (C) 2026 jpkrajewski

from enum import StrEnum


class ProviderType(StrEnum):
    KIE = "kie"
    HIGGSFIELD = "higgsfield"
    RUNNINGHUB = "runninghub"
    ELYUM = "elyum"
    APIYI = "apiyi"
    FAKE = "fake"
    FAKE_RED_FIRST = "fake_red_first"
    FAKE_CHAOS = "fake_chaos"
