# Copyright (C) 2026 jpkrajewski

import re
from functools import lru_cache

from pydantic import BaseModel, ConfigDict


class FamiliesConstants(BaseModel):
    model_config = ConfigDict(frozen=True)

    sep: str = ":"
    submit_path: str = "/wan/api/v1/services/aigc/video-generation/video-synthesis"
    tasks_path: str = "/v1/tasks"
    async_header: dict[str, str] = {"X-DashScope-Async": "enable"}
    role: str = "x-role"
    default_role: str = "reference_image"
    input_fields: frozenset[str] = frozenset({"prompt", "negative_prompt"})
    parameter_names: dict[str, str] = {"aspect_ratio": "ratio"}
    cite: re.Pattern[str] = re.compile(r"@(Image|Video|Audio)(\d+)")
    max_image_bytes: int = 7 * 1000 * 1000
    max_request_image_bytes: int = 60 * 1000 * 1000
    max_side: int = 8000
    auto: str = "auto"
    generations: str = "/v1/images/generations"
    edits: str = "/v1/images/edits"
    images: str = "image_urls"
    ours: frozenset[str] = frozenset({images, "aspect_ratio"})
    tasks: str = "/seedance/api/v3/contents/generations/tasks"
    seedance_role: str = "x-role"
    kind: dict[str, str] = {
        "first_frame": "image_url",
        "last_frame": "image_url",
        "reference_image": "image_url",
        "reference_video": "video_url",
        "reference_audio": "audio_url",
    }
    seedance_cite: re.Pattern[str] = re.compile(r"@(Image|Video|Audio)(\d+)")
    cite_as: dict[str, str] = {"Image": "图像", "Video": "视频", "Audio": "音频"}
    refused: re.Pattern[str] = re.compile(
        r"sensitive|moderat|risk|safety|PUBLIC_",
        re.IGNORECASE,
    )
    suffix: dict[str, str] = {
        "image/png": ".png",
        "image/jpeg": ".jpg",
        "image/webp": ".webp",
    }
    videos: str = "/v1/videos"
    content: str = "/content"
    completed: str = "completed"
    sizes: dict[tuple[str, ...], str] = {
        ("720p", "16:9"): "1280x720",
        ("720p", "9:16"): "720x1280",
        ("1080p", "16:9"): "1920x1080",
        ("1080p", "9:16"): "1080x1920",
        ("4k", "16:9"): "3840x2160",
        ("4k", "9:16"): "2160x3840",
    }
    content_tries: int = 8
    content_wait_s: int = 4


@lru_cache(maxsize=1)
def families_constants() -> FamiliesConstants:
    return FamiliesConstants()
