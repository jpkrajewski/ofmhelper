# Copyright (C) 2026 jpkrajewski


class PasswordRejectedError(ValueError): ...


class WrongPasswordError(PasswordRejectedError): ...
