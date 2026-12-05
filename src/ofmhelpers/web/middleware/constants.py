# Copyright (C) 2026 jpkrajewski

import re
from functools import lru_cache

from pydantic import BaseModel, ConfigDict


class MiddlewareConstants(BaseModel):
    model_config = ConfigDict(frozen=True)

    keys: tuple[str, ...] = ("user_id", "email", "role")
    stamp: str = "stamp"
    seen: str = "seen"
    since: str = "since"
    sid: str = "sid"
    session_path: str = "/session"
    viewing: str = "viewing"
    reads: frozenset[str] = frozenset({"GET", "HEAD", "OPTIONS"})
    stop_viewing_path: str = "/viewing/delete"
    ways_out: frozenset[str] = frozenset({stop_viewing_path, "/logout", session_path})
    slug: re.Pattern[str] = re.compile(r"^[a-z0-9._-]+$", re.IGNORECASE)
    track_path: str = "/api/track-direct"
    farm_internal: str = "/internal/farm/"
    bot: re.Pattern[str] = re.compile(
        r"bot|crawler|spider|facebookexternalhit|embed|preview|slurp|scan|lighthouse",
        re.IGNORECASE,
    )
    fb_app: re.Pattern[str] = re.compile(r"FBAN|FBAV|FB_IAB|FBIOS", re.IGNORECASE)
    headers: dict[str, str] = {
        "x-robots-tag": "noindex, nofollow, noarchive",
        "referrer-policy": "no-referrer",
        "x-frame-options": "DENY",
        "cache-control": "no-store",
    }
    platforms: tuple[tuple[str, ...], ...] = (
        ("instagram", "Instagram"),
        ("tiktok", "TikTok"),
        ("telegram", "Telegram"),
        ("snapchat", "Snapchat"),
        ("reddit", "Reddit"),
        ("facebook", r"FBAN|FBAV|FB_IAB|FBIOS|facebook"),
        ("x", r"Twitter|\bX\b"),
    )
    browsers: tuple[tuple[str, ...], ...] = (
        ("Edge", r"Edg"),
        ("Opera", r"OPR|Opera"),
        ("Samsung", r"SamsungBrowser"),
        ("Firefox", r"Firefox|FxiOS"),
        ("Chrome", r"CriOS|Chrome"),
        ("Safari", r"Safari"),
    )
    frame_headers: dict[str, str] = {
        "X-Frame-Options": "DENY",
        "Content-Security-Policy": "frame-ancestors 'none'",
    }
    doc_paths: frozenset[str] = frozenset({"/docs", "/redoc", "/docs/oauth2-redirect"})
    policy: str = (
        "frame-ancestors 'none'; script-src 'self' 'nonce-{nonce}'; "
        "object-src 'none'; base-uri 'self'"
    )


@lru_cache(maxsize=1)
def middleware_constants() -> MiddlewareConstants:
    return MiddlewareConstants()
