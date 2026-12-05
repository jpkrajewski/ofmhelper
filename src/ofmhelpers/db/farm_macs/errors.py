# Copyright (C) 2026 jpkrajewski


class FarmMacError(Exception): ...


class DuplicateKeyError(FarmMacError, ValueError): ...


class NoFreeSeqError(FarmMacError, RuntimeError): ...
