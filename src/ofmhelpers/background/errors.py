# Copyright (C) 2026 jpkrajewski


class BackgroundError(Exception): ...


class NotReplayableError(BackgroundError, ValueError): ...
