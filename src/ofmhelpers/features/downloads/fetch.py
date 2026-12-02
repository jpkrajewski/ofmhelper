# Copyright (C) 2026 jpkrajewski

import logging
from abc import ABC, abstractmethod
from datetime import UTC, datetime
from pathlib import Path

from ofmhelpers.db.cookies import store as login_cookies
from ofmhelpers.db.downloads import store
from ofmhelpers.db.downloads.schema import DownloadedFile
from ofmhelpers.db.jobs.schema import DownloadResult
from ofmhelpers.db.jobs.store import get_job
from ofmhelpers.db.users import store as users
from ofmhelpers.features.assets.store import register_generated_asset
from ofmhelpers.features.kinds import FileKind
from ofmhelpers.features.previews import render as previews
from ofmhelpers.features.users.viewing import viewer_for
lazy from ofmhelpers.db.jobs.schema import Job

logger = logging.getLogger(__name__)


def _on_disk(result: DownloadResult | None) -> bool:
    if result is None or not result.output_paths:
        return False
    return all(path.is_file() for path in result.output_paths)


def _team_of(user_id: int | None) -> frozenset[int]:
    user = users.get_user(user_id) if user_id is not None else None
    return viewer_for(user, viewing=None).team_ids if user is not None else frozenset()


def _already_here(user_id: int | None, urls: list[str]) -> list[DownloadResult]:
    if not urls:
        return []
    found: dict[str, list[Path]] = {}
    for file in store.stored_by(_team_of(user_id), urls):
        found.setdefault(file.url, []).append(Path(file.file_path))
    download_results: list[DownloadResult] = []
    for url, paths in found.items():
        if all(path.is_file() for path in paths):
            download_results.append(
                DownloadResult(url=url, success=True, output_paths=paths),
            )
    return download_results


class Downloader(ABC):
    @abstractmethod
    def download_all(
        self,
        urls: list[str],
        cookies: str | None,
    ) -> list[DownloadResult]: ...


def fetch(
    downloader: Downloader,
    urls: list[str],
    assets_root: str,
    user_id: int | None,
    job_id: str | None,
) -> list[DownloadResult]:
    job = get_job(job_id) if job_id else None
    before = {r.url: r for r in job.download_results() if r.success} if job else {}
    missing = []
    for each_url in urls:
        if not _on_disk(before.get(each_url)):
            missing.append(each_url)
    if job is not None:
        mapping = {}
        for each_r in _already_here(job.user_id or user_id, missing):
            mapping[each_r.url] = each_r
        before |= mapping
    wanted = []
    for missing_item in missing:
        if not _on_disk(before.get(missing_item)):
            wanted.append(missing_item)
    fetched = iter(
        downloader.download_all(wanted, login_cookies.for_user(user_id))
        if wanted
        else [],
    )
    results: list[DownloadResult] = []
    for url in urls:
        old = before.get(url)
        if old is not None and _on_disk(old):
            results.append(old)
            continue
        new = next(fetched)
        if not new.success and old is not None:
            logger.warning(
                "download job %s: %s not fetched again: %s",
                job_id,
                url,
                new.error,
            )
            old.again_error = new.error
            results.append(old)
        else:
            results.append(new)
    _keep(job, results, Path(assets_root), set(wanted))
    return results


def _keep(
    job: Job | None,
    results: list[DownloadResult],
    assets_root: Path,
    fetched: set[str],
) -> None:
    files = []
    position = 0
    for result in results:
        for path in result.output_paths:
            if path.is_file():
                asset = register_generated_asset(path, assets_root)
                files.append(
                    DownloadedFile(
                        url=result.url,
                        position=position,
                        file_path=str(path),
                        asset_path=None if asset is None else str(asset),
                    ),
                )
                if job is not None and result.url in fetched:
                    previews.drop_previews(
                        job.id,
                        position,
                        FileKind.from_ext(path.name),
                    )
            position += 1
    if job is None or job.user_id is None:
        return
    store.record(job.user_id, job.id, files, datetime.now(UTC))
    store.drop_from(job.id, position)
