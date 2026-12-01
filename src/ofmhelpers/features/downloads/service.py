# Copyright (C) 2026 jpkrajewski

lazy from ofmhelpers.features.downloads.again import Again
lazy from ofmhelpers.features.downloads.links import LinkDownloads
lazy from ofmhelpers.features.downloads.sheet import SheetDownloads


class DownloadService:
    def __init__(
        self,
        *,
        again: Again,
        media: LinkDownloads,
        videos: LinkDownloads,
        images: LinkDownloads,
        sheet: SheetDownloads,
    ) -> None:
        self.again = again
        self.media = media
        self.videos = videos
        self.images = images
        self.sheet = sheet
