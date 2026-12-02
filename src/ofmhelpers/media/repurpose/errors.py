# Copyright (C) 2026 jpkrajewski


class RepurposeError(Exception): ...


class BrokenAudioError(RepurposeError, RuntimeError): ...
