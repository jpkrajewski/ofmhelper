# Copyright (C) 2026 jpkrajewski


class ApifyError(Exception): ...


class ApifyAuthError(ApifyError): ...


class ApifyCreditError(ApifyError):
    provider = "Apify"
