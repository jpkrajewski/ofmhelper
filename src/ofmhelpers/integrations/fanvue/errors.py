# Copyright (C) 2026 jpkrajewski

from ofmhelpers.integrations.errors import ChatSourceError


class FanvueError(ChatSourceError): ...


class FanvueRefusedError(FanvueError): ...


class FanvueAuthError(FanvueError): ...
