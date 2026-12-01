# Copyright (C) 2026 jpkrajewski

import datetime as dt
import logging

from ofmhelpers.config.types import AccountFolder
from ofmhelpers.db.distribution.schema import NewPost, PostKind, PostSource
from ofmhelpers.db.tracked_accounts.store import list_accounts
lazy from ofmhelpers.db.distribution.schema import ModelPreset
lazy from ofmhelpers.db.drive_folders.models import DriveCard
lazy from ofmhelpers.db.drive_folders.schema import DriveFile
lazy from ofmhelpers.features.storage.models import ReviewPlace
lazy from ofmhelpers.features.storage.service import (
    StorageServiceFolders,
    StorageServiceReview,
)

logger = logging.getLogger(__name__)

_KINDS = frozendict({"image": PostKind.image, "video": PostKind.video})
_EPOCH = dt.datetime.fromtimestamp(0, dt.UTC)
_INSTAGRAM = "instagram"


def _made(f: DriveFile) -> dt.datetime:
    return f.created_time or _EPOCH


def _posts(files: list[DriveFile], source: PostSource, preset: str) -> list[NewPost]:
    return [
        NewPost(
            file_id=f.id,
            name=f.name,
            kind=_KINDS[f.kind],
            source=source,
            preset=preset,
        )
        for f in sorted(files, key=_made)
        if f.kind in _KINDS
    ]


class Sources:
    def __init__(
        self,
        *,
        user_id: int,
        folders: StorageServiceFolders,
        review: StorageServiceReview,
    ) -> None:
        self.user_id = user_id
        self.folders = folders
        self.review = review

    def cards(self) -> list[DriveCard]:
        board = self.folders.saved_board(viewer=self.user_id)
        return board.cards

    def of_model(self, model: ModelPreset, cards: list[DriveCard]) -> list[NewPost]:
        handles = {
            a.handle.casefold()
            for a in list_accounts(self.user_id)
            if a.platform == _INSTAGRAM and a.creator == model.creator
        }
        found: dict[str, NewPost] = {}
        for card in cards:
            if card.target.handle.casefold() not in handles:
                continue
            try:
                posts = self.found(card, model.key)
            except Exception:
                logger.exception(
                    "distribution: reading @%s's folders for %s",
                    card.target.handle,
                    model.key,
                )
                continue
            for post in posts:
                found.setdefault(post.file_id, post)
        return list(found.values())

    def found(self, card: DriveCard, preset: str) -> list[NewPost]:
        posted = _posts(card.scan.posted, PostSource.posted, preset)
        if not card.account_folder_id:
            return posted
        return posted + self._threads(card.account_folder_id, preset)

    def _threads(self, account_folder_id: str, preset: str) -> list[NewPost]:
        if self.review.client is None:
            logger.warning(
                "distribution: user %s has no Google Drive connected: no THREADS"
                " pictures are queued (connect it on /account)",
                self.user_id,
            )
            return []
        place = self.review.target()
        threads = _threads_folder(self.review, place, account_folder_id)
        if threads is None:
            return []
        sets = [f.id for f in place.drive.children(threads, folders_only=True)]
        if not sets:
            return []
        listing = place.drive.children_of(sets)
        pictures = [f for folder in sets for f in listing.of(folder)]
        return _posts(pictures, PostSource.threads, preset)


def _threads_folder(
    review: StorageServiceReview,
    place: ReviewPlace,
    account_folder_id: str,
) -> str | None:
    drive = place.drive
    parent: str | None = account_folder_id
    if review.read_live:
        account = drive.folder(account_folder_id)
        twin = drive.find_folder(place.folder_id, account.name)
        parent = twin.id if twin is not None else None
    if parent is None:
        return None
    found = drive.find_folder(parent, AccountFolder.THREADS)
    return found.id if found is not None else None
