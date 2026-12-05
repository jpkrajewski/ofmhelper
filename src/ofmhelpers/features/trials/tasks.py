# Copyright (C) 2026 jpkrajewski

import logging
import secrets
import zlib
from functools import partial
from pathlib import Path
lazy import random
lazy from collections.abc import Callable

import logfire
from pydantic import BaseModel, ConfigDict, SkipValidation

from ofmhelpers.cache import JobQueue, QueueName
from ofmhelpers.config.types import AccountFolder
from ofmhelpers.db.documents.drive_folders import DriveFile
from ofmhelpers.features.jobs.runner import Requeued
from ofmhelpers.features.previews.render import PREVIEW_ERRORS
from ofmhelpers.features.storage.client import storage_of
from ofmhelpers.features.trials import media
from ofmhelpers.features.trials.captions import captions_for, understand
from ofmhelpers.features.trials.constants import trials_constants
from ofmhelpers.features.trials.schema import Made
from ofmhelpers.features.trials.state import (
    FolderState,
    Recipe,
    ReelState,
    at,
    change,
    change_reel,
    load,
    locked,
    work_dir,
)
from ofmhelpers.integrations.storage import (
    DriveError,
    FolderGoneError,
    FolderTrashedError,
    StorageClient,
)
from ofmhelpers.media.repurpose.pipelines.pipeline import Pipeline
from ofmhelpers.media.repurpose.transformations.video import VideoSettings
lazy from ofmhelpers.features.storage.models import ReviewPlace
lazy from ofmhelpers.features.storage.service import StorageServiceReview
lazy from ofmhelpers.media.repurpose.pipelines.models import RepurposeResult

logger = logging.getLogger(__name__)

DRIVE_PROBLEM = "Google Drive did not answer. Connect it again."
MAKE_FAILED = "Could not make it"
CAPTIONS_FAILED = "Could not write captions"
UPLOAD_FAILED = "Could not upload it"


class Captioned(BaseModel):
    captions: int


class Uploaded(BaseModel):
    uploaded: int


def _someone_waits() -> bool:
    return bool(JobQueue(name=QueueName.MEDIA).line().waiting)


def _not_made(count: int) -> str:
    reels = "1 new reel" if count == 1 else f"{count} new reels"
    return f"Could not make {reels}. Click Generate trials to try again."


def _seed(key: str, made: int) -> int:
    return zlib.crc32(f"{key}:{made}".encode()) & 0x7FFFFFFF


def _page_media(copy: Path) -> None:
    try:
        media.preview(copy)
        media.poster(copy)
    except PREVIEW_ERRORS:
        logger.warning("trials: preview of %s failed", copy, exc_info=True)


def merge_posted(state: FolderState, videos: list[DriveFile]) -> None:
    known = {}
    for each_r in state.reels:
        known[each_r.key] = each_r
    listed = set()
    for video in videos:
        listed.add(video.id)
    for reel in state.reels:
        reel.posted = reel.key in listed
    new = []
    for each_f in videos:
        if each_f.id not in known:
            new.append(
                ReelState(
                    key=each_f.id,
                    name=each_f.name,
                    posted_at=each_f.created_time,
                    posted=True,
                ),
            )
    for video_item in videos:
        if video_item.id in known and video_item.created_time:
            known[video_item.id].posted_at = video_item.created_time
    kept = []
    for each_r_2 in state.reels:
        if each_r_2.out or each_r_2.key in listed:
            kept.append(each_r_2)
    state.reels = sorted([*new, *kept], key=ReelState.posted_or_never, reverse=True)


def forget_posted_folder(state: FolderState, gone_id: str) -> None:
    if state.posted_folder_id == gone_id:
        state.posted_folder_id = ""


def _why(exc: Exception, *, had_source: bool) -> str:
    if isinstance(exc, FolderGoneError):
        return trials_constants().source_gone
    if isinstance(exc, DriveError) or not had_source:
        return trials_constants().download_failed
    return MAKE_FAILED


class Draws(BaseModel, extra="allow"):
    seconds: float = 0


def pipeline_run(src: Path, out: Path, *, caption: str, seed: int) -> RepurposeResult:
    [made] = (
        Pipeline.paths(src, out)
        .seed(seed)
        .load(trials_constants().pipeline)
        .video(VideoSettings(snapchat_caption=caption))
        .run()
    )
    return made


def _draws(ran: RepurposeResult | None) -> Draws | None:
    if ran is None or ran.step is None:
        return None
    draws = Draws.model_validate(ran.step.model_dump(mode="json", exclude={"command"}))
    draws.seconds = ran.seconds
    return draws


def _recipe(reel: ReelState) -> Recipe:
    return reel.recipe or Recipe(
        seed=_seed(reel.key, reel.made - 1),
        caption=reel.caption or "",
        pipeline=trials_constants().pipeline,
    )


def _written(src: Path) -> list[str]:
    return captions_for(understand(src))


def _camera_name(source: str, taken: set[str], rng: random.Random) -> str:
    while True:
        name = f"VID_{rng.randint(1000, 9999)}.mp4"
        if name != source and name not in taken:
            return name


def _names_of(files: list[DriveFile]) -> set[str]:
    names = set()
    for file in files:
        names.add(file.name)
    return names


def _ids_of(files: list[DriveFile]) -> list[str]:
    ids = []
    for file in files:
        ids.append(file.id)
    return ids


def _video_ids(files: list[DriveFile]) -> list[str]:
    ids = []
    for file in files:
        if file.kind == "video":
            ids.append(file.id)
    return ids


def _trash(drive: StorageClient, file_ids: list[str]) -> bool:
    fine = True
    for file_id in file_ids:
        try:
            drive.trash_file(file_id)
        except FolderGoneError:  # silent: gone already, what was wanted
            continue
        except DriveError:
            logger.warning("trials: trashing %s failed", file_id, exc_info=True)
            fine = False
    return fine


class _Trials(BaseModel):
    model_config = ConfigDict(frozen=True, arbitrary_types_allowed=True)
    drive: SkipValidation[StorageClient]
    folder_id: str
    files: list[DriveFile]


class Folder:
    def __init__(
        self,
        *,
        user_id: int,
        login_id: int,
        review: StorageServiceReview,
    ) -> None:
        self.user_id = user_id
        self.login_id = login_id
        self.review = review

    def _on_disk(self, reel: ReelState) -> bool:
        path = at(self.user_id, self.login_id, reel.local)
        return path is not None and path.is_file()

    def _change(self, fn: Callable[[FolderState], None]) -> None:
        change(self.user_id, self.login_id, fn)

    def _change_reel(self, key: str, fn: Callable[[ReelState], None]) -> None:
        change_reel(self.user_id, self.login_id, key, fn)

    def _load(self) -> FolderState:
        return load(self.user_id, self.login_id)

    def _drive(self) -> ReviewPlace | None:
        try:
            found = self.review.target()
        except DriveError:
            logger.warning(
                "trials: Drive of user %s unreachable",
                self.user_id,
                exc_info=True,
            )
            self._change(lambda s: s.report(DRIVE_PROBLEM))
            return None
        self._change(lambda state: state.report(problem=None))
        return found

    def _fetch(self, drive: StorageClient, key: str) -> str:
        got = drive.download(key)
        rel = f"src/{key}-{Path(got.name).name}"
        path = work_dir(self.user_id, self.login_id) / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(got.content)
        return rel

    def _source(self, reel: ReelState) -> Path:
        root = work_dir(self.user_id, self.login_id)
        if self._on_disk(reel):
            return root / str(reel.local)
        found = self._drive() if self.review.client is not None else None
        if found is None:
            raise FileNotFoundError(reel.key)
        rel = self._fetch(found.drive, reel.key)
        self._change_reel(reel.key, partial(ReelState.source_back, local=rel))
        return root / rel

    def _download(self, drive: StorageClient) -> None:
        for reel in self._load().reels:
            if reel.out or self._on_disk(reel):
                continue
            try:
                rel = self._fetch(drive, reel.key)
            except DriveError, OSError:
                logger.warning("trials: download of %s failed", reel.key, exc_info=True)
                self._change_reel(reel.key, ReelState.mark_download_failed)
                continue
            self._change_reel(reel.key, partial(ReelState.mark_downloaded, local=rel))

    def _list_posted(self, drive: StorageClient) -> bool:
        posted_id = self._load().posted_folder_id
        if not posted_id:
            return False
        try:
            drive.folder(posted_id)
            files = drive.children(posted_id)
        except FolderTrashedError:  # silent: page reads it as no POSTED
            logger.info("trials: POSTED of %s is trashed", self.login_id, exc_info=True)
            self._change(lambda s: forget_posted_folder(s, posted_id))
            return False
        except DriveError:
            logger.warning(
                "trials: POSTED of %s unreadable",
                self.login_id,
                exc_info=True,
            )
            self._change(lambda s: s.report(DRIVE_PROBLEM))
            return False
        videos = []
        for file in files:
            if file.kind == "video":
                videos.append(file)
        self._change(lambda s: merge_posted(s, videos))
        return True

    def make_trials(self) -> Made | Requeued:
        found = self._drive()
        read = found is not None and self._list_posted(found.drive)
        if found is not None:
            self._download(found.drive)
        state = self._load()
        keys = []
        for todo_item in state.todo:
            if self._on_disk(todo_item):
                keys.append(todo_item.key)
        if read and not state.todo:
            self._change(lambda s: s.tell(trials_constants().nothing_new))
        made: list[bool] = []
        for i, key in enumerate(keys):
            made.append(self.make(key))
            if i + 1 < len(keys) and _someone_waits():
                logger.info(
                    "trials: Generate of %s lets the line in after %d of %d",
                    self.login_id,
                    i + 1,
                    len(keys),
                )
                return Requeued()
        if left := len(self._load().todo):
            self._change(lambda s: s.tell(_not_made(left)))
        return Made(generated=made.count(True), failed=made.count(False))

    def generate_reels(self, keys: list[str] | None = None) -> Made:
        state = self._load()
        wanted = []
        for reel in state.reels:
            if keys is None or reel.key in keys:
                wanted.append(reel.key)
        made = []
        for key in wanted:
            made.append(self.make(key))
        return Made(generated=made.count(True), failed=made.count(False))

    def make(self, key: str, *, restore: bool = False) -> bool:
        reel = self._load().reel(key)
        if reel is None:
            return False
        out_rel = f"out/{key}.mp4"
        out = work_dir(self.user_id, self.login_id) / out_rel
        making = out.with_name(f".{key}.making.mp4")
        src: Path | None = None
        try:
            src = self._source(reel)
            if restore:
                choices, recipe = reel.captions, _recipe(reel)
            else:
                choices = reel.captions or ([] if reel.caption else _written(src))
                recipe = Recipe(
                    seed=_seed(key, reel.made),
                    caption=reel.caption or choices[0],
                    pipeline=trials_constants().pipeline,
                )
            making.parent.mkdir(parents=True, exist_ok=True)
            with logfire.span("trials pipeline {key}", key=key):
                ran = pipeline_run(
                    src,
                    making,
                    caption=recipe.caption,
                    seed=recipe.seed,
                )
            if not restore:
                drew = _draws(ran)
                recipe.draws = drew.model_dump() if drew else None
            making.replace(out)
            with logfire.span("trials page media {key}", key=key):
                _page_media(out)
        except Exception as exc:
            logger.warning("trials: making %s failed", key, exc_info=True)
            making.unlink(missing_ok=True)
            error = _why(exc, had_source=src is not None)
            failed = ReelState.upload_failed if restore else ReelState.mark_failed
            self._change_reel(key, partial(failed, error=error))
            return False
        if restore:
            self._change_reel(key, ReelState.restored)
        else:
            self._change_reel(
                key,
                lambda key_item: key_item.mark_made(out_rel, choices, recipe),
            )
        return True

    def write_captions(self, key: str) -> Captioned:
        reel = self._load().reel(key)
        if reel is None:
            logger.warning("trials: captions of %s failed: no such reel", key)
            return self._captions_failed(key)
        try:
            choices = _written(self._source(reel))
        except Exception:
            logger.warning("trials: captions of %s failed", key, exc_info=True)
            return self._captions_failed(key)
        self._change_reel(key, lambda key_item: key_item.mark_captions(choices))
        return Captioned(captions=len(choices))

    def _captions_failed(self, key: str) -> Captioned:
        self._change_reel(
            key,
            lambda key_item: key_item.captions_failed(CAPTIONS_FAILED),
        )
        return Captioned(captions=0)

    def _trials_folder(self, place: ReviewPlace, account_folder_id: str) -> str:
        with locked(
            self.user_id,
            self.login_id,
            "trials-folder",
            trials_constants().folder_lock_s,
        ):
            return self.review.account_subfolder(
                place,
                account_folder_id,
                AccountFolder.TRIALS,
            )

    def _open_trials(self, account_folder_id: str) -> _Trials | None:
        found = self._drive()
        if found is None:
            return None
        drive = found.drive
        try:
            trials_id = self._trials_folder(found, account_folder_id)
            self._change(lambda s: s.remember_trials_folder(trials_id))
            return _Trials(
                drive=drive,
                folder_id=trials_id,
                files=drive.children(trials_id),
            )
        except DriveError:
            logger.warning(
                "trials: TRIALS folder for %s failed",
                self.login_id,
                exc_info=True,
            )
            self._change(lambda s: s.report(DRIVE_PROBLEM))
            return None

    def _batch_failed(self, keys: list[str]) -> None:
        def back(state: FolderState) -> None:
            for reel in state.reels:
                if reel.key in keys:
                    reel.upload_failed(UPLOAD_FAILED)

        self._change(back)

    def _restored(self, keys: list[str]) -> list[str]:
        state = self._load()
        ready = []
        for key in keys:
            reel = state.reel(key)
            path = at(self.user_id, self.login_id, reel.out) if reel else None
            if path is not None and path.is_file():
                ready.append(key)
                continue
            with logfire.span("trials remake {key}", key=key, login_id=self.login_id):
                if self.make(key, restore=True):
                    ready.append(key)
        return ready

    def upload_trials(self, account_folder_id: str, keys: list[str]) -> Uploaded:
        keys = self._restored(keys)
        if not keys:
            return Uploaded(uploaded=0)
        opened = self._open_trials(account_folder_id)
        if opened is None:
            self._batch_failed(keys)
            return Uploaded(uploaded=0)
        drive, trials_id, old = opened.drive, opened.folder_id, opened.files
        rng = secrets.SystemRandom()
        taken = _names_of(old)
        state = self._load()
        landed: dict[str, DriveFile] = {}
        try:
            for key in keys:
                reel = state.reel(key)
                path = at(self.user_id, self.login_id, reel.out) if reel else None
                if reel is None or path is None or not path.is_file():
                    raise FileNotFoundError(key)
                name = _camera_name(reel.name, taken, rng)
                landed[key] = drive.upload(trials_id, path, name, "video/mp4")
                taken.add(name)
        except DriveError, OSError:
            logger.warning("trials: upload to %s failed", self.login_id, exc_info=True)
            _trash(drive, _ids_of(list(landed.values())))
            self._batch_failed(keys)
            return Uploaded(uploaded=0)
        replaced = _trash(drive, _video_ids(old))

        def in_drive(now: FolderState) -> None:
            for reel in now.reels:
                if reel.key in landed:
                    reel.mark_uploaded(landed[reel.key].name)
                else:
                    reel.left_drive()
            now.report(None if replaced else DRIVE_PROBLEM)

        self._change(in_drive)
        return Uploaded(uploaded=len(landed))


def _folder(user_id: int, login_id: int) -> Folder:
    review = storage_of(user_id, interactive=False).uploads.review
    return Folder(user_id=user_id, login_id=login_id, review=review)


def make_trials(
    *,
    user_id: int,
    login_id: int,
    refresh_token: str = "",  # noqa: ARG001
) -> Made | Requeued:
    return _folder(user_id, login_id).make_trials()


def generate_reels(
    *,
    user_id: int,
    login_id: int,
    keys: list[str] | None = None,
    refresh_token: str = "",  # noqa: ARG001
) -> Made:
    return _folder(user_id, login_id).generate_reels(keys)


def write_captions(
    *,
    user_id: int,
    login_id: int,
    key: str,
    refresh_token: str = "",  # noqa: ARG001
) -> Captioned:
    return _folder(user_id, login_id).write_captions(key)


def upload_trials(
    *,
    user_id: int,
    login_id: int,
    account_folder_id: str,
    keys: list[str],
    refresh_token: str = "",  # noqa: ARG001
) -> Uploaded:
    return _folder(user_id, login_id).upload_trials(account_folder_id, keys)
