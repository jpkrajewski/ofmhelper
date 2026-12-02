# Copyright (C) 2026 jpkrajewski

from functools import lru_cache

from pydantic import BaseModel, ConfigDict


class MonitoringConstants(BaseModel):
    model_config = ConfigDict(frozen=True)

    heartbeat_s: int = 300
    monitor: str = "sweeps"
    logged_arguments: frozenset[str] = frozenset(
        {
            "account_id",
            "active",
            "application_id",
            "approved",
            "aspect_ratio",
            "audio",
            "batch",
            "color",
            "copies",
            "date_from",
            "date_to",
            "not_uploaded",
            "va",
            "device",
            "device_id",
            "dl",
            "download",
            "export",
            "file_id",
            "group",
            "hidden",
            "image_manifest",
            "index",
            "job",
            "job_id",
            "keep",
            "kind",
            "limit",
            "link",
            "links",
            "login_id",
            "mirror",
            "mirror_pct",
            "model",
            "offset",
            "output_name",
            "page",
            "path",
            "pictures_manifest",
            "posted",
            "preset",
            "preset_id",
            "preset_name",
            "profile",
            "profiles",
            "prompt",
            "provider",
            "rank",
            "ratio",
            "resolution",
            "role",
            "root",
            "section",
            "selected",
            "size",
            "special",
            "strength",
            "target",
            "trim_secs",
            "upload",
            "upload_id",
            "urls",
            "user_id",
            "video_manifest",
            "videos_manifest",
        },
    )
    hidden: str = "[hidden]"


@lru_cache(maxsize=1)
def monitoring_constants() -> MonitoringConstants:
    return MonitoringConstants()
