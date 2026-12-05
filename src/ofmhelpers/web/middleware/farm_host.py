# Copyright (C) 2026 jpkrajewski

from starlette.datastructures import Headers
lazy from starlette.types import ASGIApp, Receive, Scope, Send

from ofmhelpers.config import settings


def _bare_host(host: str) -> str:
    return host.split(":", 1)[0].lower()


class FarmHostMiddleware:
    internal_prefix = "/internal/farm/"

    def __init__(self, app: ASGIApp, farm_app: ASGIApp) -> None:
        self.app = app
        self.farm_app = farm_app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if self._for_farm_app(scope):
            await self.farm_app(scope, receive, send)
            return
        await self.app(scope, receive, send)

    @classmethod
    def _for_farm_app(cls, scope: Scope) -> bool:
        if scope["type"] not in ("http", "websocket"):
            return False
        if scope["path"].startswith(cls.internal_prefix):
            return False
        return cls._is_farm_host(scope)

    @staticmethod
    def _is_farm_host(scope: Scope) -> bool:
        farm_host = settings.farm.host
        if not farm_host:
            return False
        host = Headers(scope=scope).get("host", "")
        return _bare_host(host) == farm_host.lower()
