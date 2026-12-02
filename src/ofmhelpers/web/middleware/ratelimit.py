# Copyright (C) 2026 jpkrajewski

import logging
from typing import override

from fastapi.concurrency import run_in_threadpool
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.responses import JSONResponse, Response
lazy from starlette.requests import Request

from ofmhelpers.cache.constants import cache_constants
from ofmhelpers.cache.rate_limit import LOGIN_BUCKET as _LOGIN_BUCKET
from ofmhelpers.cache.rate_limit import (
    clear_failed_logins,
    client_id,
    login_blocked,
    record_failed_login,
    record_refused_webhook,
    webhook_blocked,
)
from ofmhelpers.cache.rate_limit import counter_key as _key
from ofmhelpers.cache.rate_limit import hit as _hit
from ofmhelpers.config import settings

__all__ = [
    "WRITE_METHODS",
    "_LOGIN_BUCKET",
    "WriteRateLimitMiddleware",
    "_key",
    "clear_failed_logins",
    "client_id",
    "login_blocked",
    "record_failed_login",
    "record_refused_webhook",
    "webhook_blocked",
]

logger = logging.getLogger(__name__)

WRITE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})


class WriteRateLimitMiddleware(BaseHTTPMiddleware):
    @override
    async def dispatch(
        self,
        request: Request,
        call_next: RequestResponseEndpoint,
    ) -> Response:
        web = settings.web
        if (
            not web.rate_limit_enabled
            or request.method not in WRITE_METHODS
            or request.url.path.startswith("/events/")
        ):
            return await call_next(request)

        identifier = client_id(request)
        count = await run_in_threadpool(
            _hit,
            cache_constants().write_bucket,
            identifier,
            web.write_rate_limit_window_s,
        )
        if count > web.write_rate_limit_requests:
            logger.warning(
                "write rate limit exceeded: %s %s from %s (%d in %ds)",
                request.method,
                request.url.path,
                identifier,
                count,
                web.write_rate_limit_window_s,
            )
            return JSONResponse(
                {"detail": "Too many requests"},
                status_code=429,
                headers={"Retry-After": str(web.write_rate_limit_window_s)},
            )
        return await call_next(request)
