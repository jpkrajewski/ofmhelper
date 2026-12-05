# Copyright (C) 2026 jpkrajewski

from ofmhelpers.integrations.errors import ChatSourceError


class StackedError(ChatSourceError): ...


class StackedAuthError(StackedError): ...


class StackedForbiddenError(StackedError): ...
