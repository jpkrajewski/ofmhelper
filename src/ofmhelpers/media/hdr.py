# Copyright (C) 2026 jpkrajewski

from ofmhelpers.media.constants import media_constants


def sdr_filters(transfer: str | None, primaries: str | None, space: str | None) -> str:
    if transfer not in media_constants().hdr_transfers:
        return ""
    return (
        f"zscale=tin={transfer}"
        f":pin={primaries or 'bt2020'}"
        f":min={space or 'bt2020nc'}"
        f":t=bt709:p=bt709:m=bt709:npl={media_constants().sdr_white_nits},format=yuv42"
        "0p,"
    )
