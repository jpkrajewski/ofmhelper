# Copyright (C) 2026 jpkrajewski


from ofmhelpers.features.storage.bin import StorageServiceBin
from ofmhelpers.features.storage.folders import StorageServiceFolders
from ofmhelpers.features.storage.page import StorageServicePage
from ofmhelpers.features.storage.review import StorageServiceReview
from ofmhelpers.features.storage.sheet import StorageServiceSheet
from ofmhelpers.features.storage.space import StorageServiceSpace
from ofmhelpers.features.storage.uploads import StorageServiceUploads
from ofmhelpers.features.storage.va_folders import StorageServiceVaFolders

__all__ = [
    "StorageService",
    "StorageServiceBin",
    "StorageServiceFolders",
    "StorageServicePage",
    "StorageServiceReview",
    "StorageServiceSheet",
    "StorageServiceSpace",
    "StorageServiceUploads",
    "StorageServiceVaFolders",
]


class StorageService:
    def __init__(
        self,
        *,
        uploads: StorageServiceUploads,
        space: StorageServiceSpace,
        page: StorageServicePage,
        recycle_bin: StorageServiceBin,
        sheet: StorageServiceSheet,
    ) -> None:
        self.uploads = uploads
        self.space = space
        self.page = page
        self.recycle_bin = recycle_bin
        self.sheet = sheet
