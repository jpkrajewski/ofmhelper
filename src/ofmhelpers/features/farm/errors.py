# Copyright (C) 2026 jpkrajewski


class FarmError(Exception): ...


class EnrolRefusedError(FarmError):
    status_code = 403


class EnrolRateLimitedError(FarmError):
    status_code = 429


class MacUnreachableError(FarmError): ...


class TicketKeyError(FarmError): ...


class ReplyTooLargeError(FarmError): ...
