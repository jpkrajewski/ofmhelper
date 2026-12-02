# Copyright (C) 2026 jpkrajewski

import hashlib
lazy from pathlib import Path

from ofmhelpers.integrations.downloaders.constants import downloaders_constants
from ofmhelpers.integrations.downloaders.models import DownloadResult, VideoInfo
from ofmhelpers.integrations.downloaders.sites import images_first
from ofmhelpers.media import fake_media
lazy from ofmhelpers.integrations.instagram.fake import CDN


def _stem(url: str) -> str:
    return "fake-" + hashlib.sha256(url.encode()).hexdigest()[:10]


def info(url: str) -> VideoInfo:
    if downloaders_constants().fail in url:
        return VideoInfo(url=url, error="ERROR: Video unavailable")
    if downloaders_constants().login in url:
        return VideoInfo(url=url, error=downloaders_constants().login_required)
    if images_first(url):
        return VideoInfo(url=url, error=downloaders_constants().no_video)
    return VideoInfo(
        url=url,
        seconds=downloaders_constants().long_seconds
        if downloaders_constants().long in url
        else float(fake_media.MP4_SECONDS),
        thumbnail=_thumbnail(url) if downloaders_constants().thumb in url else None,
    )


def _thumbnail(url: str) -> str:
    return f"{CDN}/{_stem(url)}.jpg"


def video(url: str, output_dir: Path) -> DownloadResult:
    if downloaders_constants().fail in url:
        return DownloadResult(url=url, success=False, error="ERROR: Video unavailable")
    output_dir.mkdir(parents=True, exist_ok=True)
    path = output_dir / f"{_stem(url)}.mp4"
    path.write_bytes(fake_media.mp4())
    return DownloadResult(url=url, success=True, output_paths=[path])


def images(url: str, output_dir: Path) -> DownloadResult:
    if downloaders_constants().fail in url:
        return DownloadResult(url=url, success=False, error="gallery-dl: 404 Not Found")
    output_dir.mkdir(parents=True, exist_ok=True)
    paths = []
    for i, color in enumerate(("salmon", "steelblue"), start=1):
        path = output_dir / f"{_stem(url)}_{i}.jpg"
        path.write_bytes(fake_media.image(color))
        paths.append(path)
    return DownloadResult(url=url, success=True, output_paths=paths)
