# Copyright (C) 2026 jpkrajewski

import re
from functools import lru_cache

from pydantic import BaseModel, ConfigDict


class ApiyiConstants(BaseModel):
    model_config = ConfigDict(frozen=True)

    models_path: str = "/v1/models"
    local: str = "file://"
    image_suffixes: frozenset[str] = frozenset(
        {".jpg", ".jpeg", ".png", ".bmp", ".webp"},
    )
    video_suffixes: frozenset[str] = frozenset({".mp4", ".mov"})
    audio_suffixes: frozenset[str] = frozenset({".wav", ".mp3"})
    host: str = "api.apiyi.com"
    files_host: str = "fake-oss.apiyi.com"
    submit: str = "/wan/api/v1/services/aigc/video-generation/video-synthesis"
    tasks: str = "/v1/tasks/"
    models: str = "/v1/models"
    frames: frozenset[str] = frozenset({"first_frame", "last_frame"})
    references: frozenset[str] = frozenset(
        {"reference_image", "reference_video", "reference_audio"},
    )
    resolutions: frozenset[str] = frozenset({"480P", "720P", "1080P"})
    fake_families_files_host: str = "fake-oss.apiyi.com"
    wan: str = "wan"
    seedance: str = "seedance"
    default: str = "default"
    group_of_prefix: tuple[tuple[str, str], ...] = (
        ("wan", wan),
        ("happyhorse", wan),
        ("doubao-seedance", seedance),
        ("seedance", seedance),
    )
    provider: str = "APIYI"
    completed: frozenset[str] = frozenset({"completed", "succeeded", "success"})
    http_auth: int = 401
    http_forbidden: int = 403
    http_payment_required: int = 402
    http_too_many: int = 429
    no_money: re.Pattern[str] = re.compile(
        r"quota|额度|余额|balance|saldo|guthaben|solde",
        re.IGNORECASE,
    )
    no_channel: re.Pattern[str] = re.compile(
        r"no available channel|无可用渠道",
        re.IGNORECASE,
    )
    group: re.Pattern[str] = re.compile(r"group\s+(\S+)", re.IGNORECASE)
    model: re.Pattern[str] = re.compile(r"for model\s+(\S+)", re.IGNORECASE)
    billing_mode: re.Pattern[str] = re.compile(
        r"billing mode\s*\[([^\]]*)\]",
        re.IGNORECASE,
    )
    group_names: dict[str, str] = {
        "wan": "wan",
        "seedance": "seedance",
        "default": "default",
    }
    pay_as_you_go: str = "pay-as-you-go"
    refused_code: re.Pattern[str] = re.compile(
        r"inspection|infringement",
        re.IGNORECASE,
    )
    code_in_message: re.Pattern[str] = re.compile(r"^\[(\w+)\]\s*(.*)$", re.DOTALL)
    unfetched: re.Pattern[str] = re.compile(
        r"failed to download\s+\S*/files/ai/",
        re.IGNORECASE,
    )


@lru_cache(maxsize=1)
def apiyi_constants() -> ApiyiConstants:
    return ApiyiConstants()
