# Copyright (C) 2026 jpkrajewski


class NotALinkError(ValueError):
    def __init__(self) -> None:
        super().__init__("Paste links only, separated by spaces or new lines")
