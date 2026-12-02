# Copyright (C) 2026 jpkrajewski


class PinterestError(Exception):
    def __init__(self, message: str, *, permanent: bool = False) -> None:
        super().__init__(message)
        self.permanent = permanent


class PinterestRateLimitedError(PinterestError):
    def __init__(self, *, retry_after: float | None) -> None:
        super().__init__("Pinterest rate limited this account: waiting")
        self.retry_after = retry_after


class PinterestMediaError(PinterestError):
    def __init__(self, message: str) -> None:
        super().__init__(message, permanent=True)


class PinterestLoggedOutError(PinterestError):
    def __init__(self) -> None:
        super().__init__(
            "Pinterest logged this account out: upload its cookies again",
            permanent=True,
        )
