# Copyright (C) 2026 jpkrajewski

import logging
import re
import time
from urllib.parse import urlsplit

from pydantic import BaseModel, ValidationError
from redis.exceptions import RedisError
from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import Response
lazy from starlette.types import ASGIApp, Receive, Scope, Send

from ofmhelpers.cache import get_redis
from ofmhelpers.config import settings
from ofmhelpers.db.short_links.schema import LinkHitKind, SelfClick
from ofmhelpers.features.links import bridge as self_links
from ofmhelpers.web.middleware.constants import middleware_constants
from ofmhelpers.web.templates_config import render

logger = logging.getLogger(__name__)


class _Beacon(BaseModel):
    slug: str | None = None
    referrer: str | None = None


def _app_hosts() -> set[str]:
    host = urlsplit(settings.web.base_url).hostname if settings.web.base_url else None
    if not host:
        return set()
    twin = host[4:] if host.startswith("www.") else f"www.{host}"
    return {host, twin}


def is_tunnel_host(host: str) -> bool:
    name = host.lower().rsplit(":", 1)[0] if host.count(":") == 1 else host.lower()
    return name.endswith(tuple(settings.links.tunnel_suffixes()))


def _is_bridge_host(host: str) -> bool:
    return is_tunnel_host(host) or host in set(self_links.active_hosts())


def _platform(ua: str) -> str | None:
    return next(
        (name for name, pat in middleware_constants().platforms if re.search(pat, ua)),
        None,
    )


def _device(ua: str) -> str | None:
    if re.search(r"iPad|Tablet", ua, re.IGNORECASE):
        return "tablet"
    if re.search(r"Mobi|Android|iPhone|iPod", ua, re.IGNORECASE):
        return "mobile"
    return "desktop" if ua else None


def _browser(ua: str) -> str | None:
    if not ua:
        return None
    return next(
        (name for name, pat in middleware_constants().browsers if re.search(pat, ua)),
        "Other",
    )


def _is_http(url: str) -> bool:
    return url.lower().startswith(("http://", "https://"))


def _cut(value: str | None, limit: int) -> str | None:
    return value[:limit] if value else value


def _visitor(
    request: Request,
    kind: LinkHitKind,
    link_id: int,
    *,
    referrer: str | None = None,
) -> SelfClick:
    headers = request.headers
    headers_item = headers.get("user-agent", "")
    client = request.client.host if request.client else None
    return SelfClick(
        link_id=link_id,
        kind=kind,
        ip=_cut(headers.get("cf-connecting-ip") or client, 64),
        country=_cut(headers.get("cf-ipcountry") or None, 8),
        region=_cut(headers.get("cf-region") or None, 64),
        city=_cut(headers.get("cf-ipcity") or None, 128),
        tz=_cut(headers.get("cf-timezone") or None, 64),
        referrer=_cut(referrer or headers.get("referer") or None, 2048),
        platform=_platform(headers_item),
        device=_device(headers_item),
        browser=_browser(headers_item),
        ua=_cut(headers_item, 1000) or None,
    )


def _record(click: SelfClick) -> None:
    try:
        self_links.record_click(click)
    except Exception:
        logger.warning("bridge %s not recorded", click.kind, exc_info=True)


def _client_ip(request: Request) -> str:
    client = request.client.host if request.client else None
    return request.headers.get("cf-connecting-ip") or client or "?"


def _allow(request: Request) -> bool:
    limit = settings.links.bridge_rate_per_min
    key = f"bridge:rl:{_client_ip(request)}:{int(time.time() // 60)}"
    try:
        redis = get_redis()
        count = redis.incr(key)
        if count == 1:
            redis.expire(key, 120)
    except RedisError:
        logger.warning("bridge: rate limit unavailable (Redis), allowed", exc_info=True)
        return True
    return count <= limit


class BridgeMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        request = Request(scope, receive)
        host = (request.url.hostname or "").lower()
        if host and host not in _app_hosts() and _is_bridge_host(host):
            response = await self._handle(request, host)
            await response(scope, receive, send)
            return
        await self.app(scope, receive, send)

    async def _handle(self, request: Request, host: str) -> Response:
        path = request.url.path
        if request.method == "POST" and path == middleware_constants().track_path:
            return await self._track(request, host)
        if request.method in ("GET", "HEAD"):
            slug = path.strip("/")
            if slug and "/" not in slug and middleware_constants().slug.match(slug):
                return await self._page(request, host, slug)
        return await self._not_found(request)

    async def _not_found(self, request: Request) -> Response:
        response = await run_in_threadpool(
            render,
            request,
            "bridge.html",
            {"destination": None},
            404,
        )
        response.headers.update(middleware_constants().headers)
        return response

    async def _page(self, request: Request, host: str, slug: str) -> Response:
        headers = request.headers.get("user-agent", "")
        link = await run_in_threadpool(self_links.bridge_target, host, slug)
        if link is None or not _is_http(link.destination):
            return await self._not_found(request)
        if (
            request.method == "GET"
            and not middleware_constants().bot.search(headers)
            and _allow(request)
        ):
            await run_in_threadpool(
                _record,
                _visitor(request, LinkHitKind.VIEW, link.id),
            )
        response = await run_in_threadpool(
            render,
            request,
            "bridge.html",
            {
                "destination": link.destination,
                "slug": slug,
                "blocked": bool(middleware_constants().fb_app.search(headers)),
            },
        )
        response.headers.update(middleware_constants().headers)
        return response

    async def _track(self, request: Request, host: str) -> Response:
        try:
            body = _Beacon.model_validate_json(await request.body())
        except ValidationError:
            logger.debug("bridge: track body refused", exc_info=True)
            return Response(status_code=204, headers=middleware_constants().headers)
        slug = (body.slug or "").strip("/")
        if (
            slug
            and "/" not in slug
            and middleware_constants().slug.match(slug)
            and _allow(request)
        ):
            link = await run_in_threadpool(self_links.bridge_target, host, slug)
            if link is not None:
                await run_in_threadpool(
                    _record,
                    _visitor(
                        request,
                        LinkHitKind.CLICK,
                        link.id,
                        referrer=body.referrer,
                    ),
                )
        return Response(status_code=204, headers=middleware_constants().headers)
