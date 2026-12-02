# Copyright (C) 2026 jpkrajewski

from ofmhelpers.constants import ofmhelpers_constants


def redact(text: str) -> str:
    constants = ofmhelpers_constants()
    return constants.params.sub(
        rf"\g<1>{constants.mask}",
        path_tokens(constants.keys.sub(constants.mask, text)),
    )


def path_tokens(text: str) -> str:
    return ofmhelpers_constants().path_tokens.sub(
        rf"\g<1>{ofmhelpers_constants().mask}",
        text,
    )
