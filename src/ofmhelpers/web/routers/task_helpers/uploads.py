# Copyright (C) 2026 jpkrajewski

lazy from pathlib import Path

from fastapi import Request

from ofmhelpers.features.assets import store
from ofmhelpers.features.assets.store import (
    assets_root,
    assets_root_for_actor,
    assets_root_for_user,
    in_asset_root,
    make_job_dir,
    register_generated_asset,
    register_grouped_results,
    safe_filename,
    save_asset,
    save_upload,
    strip_asset_hash_prefix,
    uploads_root,
)
from ofmhelpers.features.kinds import FileKind
from ofmhelpers.web.middleware import AuthMiddleware

__all__ = [
    "assets_root",
    "assets_root_for",
    "assets_root_for_actor",
    "assets_root_for_user",
    "in_asset_root",
    "make_job_dir",
    "register_generated_asset",
    "register_grouped_results",
    "require_upload_kind",
    "safe_filename",
    "save_asset",
    "save_upload",
    "strip_asset_hash_prefix",
    "uploads_root",
]


def assets_root_for(request: Request) -> Path:
    return assets_root_for_user(AuthMiddleware.user(request).id)


def require_upload_kind(name: str | None, allowed: frozenset[FileKind]) -> str:
    safe = safe_filename(name)
    store.require_upload_kind(FileKind.from_ext(safe), allowed)
    return safe
