# Copyright (C) 2026 jpkrajewski

from typing import override

from ofmhelpers.features.downloads.fetch import Downloader, fetch
from ofmhelpers.integrations.downloaders.generic import download_all
lazy from ofmhelpers.integrations.downloaders.models import DownloadResult

TASK = "download_videos"


class VideoDownloader(Downloader):
    @override
    def download_all(
        self,
        urls: list[str],
        cookies: str | None,
    ) -> list[DownloadResult]:
        return download_all(urls, cookies=cookies)


def run_downloads(
    urls: list[str],
    assets_root: str,
    user_id: int | None = None,
    job_id: str | None = None,
) -> list[DownloadResult]:
    return fetch(VideoDownloader(), urls, assets_root, user_id, job_id)
