# Copyright (C) 2026 jpkrajewski

import secrets

from starlette.datastructures import MutableHeaders
lazy from starlette.types import ASGIApp, Message, Receive, Scope, Send

from ofmhelpers.config import settings
from ofmhelpers.web.constants import web_constants
from ofmhelpers.web.middleware.constants import middleware_constants


class FrameGuardMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        nonce = secrets.token_urlsafe(16)
        scope.setdefault("state", {})[web_constants().nonce_key] = nonce
        docs = (
            scope["path"] in middleware_constants().doc_paths
            and not settings.infra.production
        )

        async def guarded(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers.setdefault(
                    "X-Frame-Options",
                    middleware_constants().frame_headers["X-Frame-Options"],
                )
                headers.setdefault(
                    "Content-Security-Policy",
                    middleware_constants().frame_headers["Content-Security-Policy"]
                    if docs
                    else middleware_constants().policy.format(nonce=nonce),
                )
            await send(message)

        await self.app(scope, receive, guarded)
