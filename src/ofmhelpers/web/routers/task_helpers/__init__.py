# Copyright (C) 2026 jpkrajewski

from ofmhelpers.features.assets.names import download_name
from ofmhelpers.web.routers.task_helpers.manifests import (
    build_ordered_paths,
    keep_files,
    keep_videos,
    resolve_existing_ref,
)
from ofmhelpers.web.routers.task_helpers.pending import (
    FixedText,
    ParamCount,
    ParamValue,
    PendingText,
)
from ofmhelpers.web.routers.task_helpers.responses import (
    asset_card,
    job_assets,
    job_inputs,
    job_status_payload,
    reference_asset,
)
from ofmhelpers.web.routers.task_helpers.routes import JobPage, add_job_routes
from ofmhelpers.web.routers.task_helpers.serving import media_response, serve_job_file
from ofmhelpers.web.routers.task_helpers.uploads import (
    assets_root,
    assets_root_for,
    assets_root_for_actor,
    assets_root_for_user,
    in_asset_root,
    make_job_dir,
    register_generated_asset,
    register_grouped_results,
    require_upload_kind,
    safe_filename,
    save_asset,
    save_upload,
    strip_asset_hash_prefix,
    uploads_root,
)

__all__ = [
    "FixedText",
    "JobPage",
    "ParamCount",
    "ParamValue",
    "PendingText",
    "add_job_routes",
    "asset_card",
    "assets_root",
    "assets_root_for",
    "assets_root_for_actor",
    "assets_root_for_user",
    "build_ordered_paths",
    "download_name",
    "in_asset_root",
    "job_assets",
    "job_inputs",
    "job_status_payload",
    "keep_files",
    "keep_videos",
    "make_job_dir",
    "media_response",
    "reference_asset",
    "register_generated_asset",
    "register_grouped_results",
    "require_upload_kind",
    "resolve_existing_ref",
    "safe_filename",
    "save_asset",
    "save_upload",
    "serve_job_file",
    "strip_asset_hash_prefix",
    "uploads_root",
]
