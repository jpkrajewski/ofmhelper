# Copyright (C) 2026 jpkrajewski

from functools import lru_cache

from pydantic import BaseModel, ConfigDict


class MediaConstants(BaseModel):
    model_config = ConfigDict(frozen=True)

    exposure_stops_per_unit: float = 1 / 150
    contrast_gamma_per_unit: float = 1 / 200
    contrast_saturation_per_unit: float = 1 / 90
    sharpen_per_unit: float = 1 / 50
    particles_grain_per_unit: float = 0.1
    fps: str = "60000/1001"
    timescale: str = "60000"
    video_bitrate: str = "28M"
    video_maxrate: str = "31M"
    video_bufsize: str = "28M"
    x264_preset: str = "veryfast"
    x264_params: str = "bframes=0:colorprim=bt709:transfer=bt709:colormatrix=bt709"
    drop_sei: str = "filter_units=remove_types=6"
    audio_bitrate: str = "192k"
    audio_rate: str = "44100"
    audio_channels: str = "2"
    short_side_4k: int = 2160
    capcut_format_tags: dict[str, str] = {
        "Hw": "1",
        "bitrate": "55000000",
        "maxrate": "0",
        "te_is_reencode": "1",
    }
    capcut_handlers: dict[str, str] = {"v": "VideoHandler", "a": "SoundHandler"}
    capcut_encoder: str = "Lavf61.1.100"
    encoder_key: bytes = b"encoder"
    placeholder_key: bytes = b"zzcodec"
    compressor_name_offset: int = 42
    compressor_name_len: int = 32
    hdr_transfers: frozenset[str] = frozenset({"arib-std-b67", "smpte2084"})
    sdr_white_nits: int = 203
    min_quality: int = 80
    quality_step: int = 5
    downscale_step: float = 0.8
    fittable_suffixes: frozenset[str] = frozenset(
        {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tiff"},
    )
    supported_extensions: tuple[str, ...] = (
        ".jpg",
        ".jpeg",
        ".png",
        ".webp",
        ".bmp",
        ".tiff",
    )
    manifest_name: str = ".clean_manifest.json"
    containers: set[bytes] = {b"moov", b"trak", b"mdia", b"minf", b"stbl", b"edts"}
    header: int = 8
    large_header: int = 16
    epoch_1904: int = 2082844800
    duration_offset: dict[bytes, int] = {b"mvhd": 16, b"tkhd": 20}
    side_by_side_fps: int = 30
    turns: dict[int, str] = {
        90: "transpose=clock",
        180: "hflip,vflip",
        270: "transpose=cclock",
    }
    join_audio: tuple[str, ...] = ("-c:a", "aac", "-ar", "48000", "-ac", "2")
    crf: int = 23
    uniqify_fps: int = 30
    max_width: int = 720
    uniqify_audio_bitrate: str = "192k"
    uniqify_audio_rate: int = 44100
    uniqify_audio_channels: int = 2
    strength_boost: float = 1.02
    neutral: dict[str, float] = {
        "speed": 1.0,
        "saturation": 1.0,
        "contrast": 1.0,
        "brightness": 0.0,
        "zoom": 1.0,
        "noise": 0.0,
        "volume": 1.0,
    }
    convertible_suffixes: frozenset[str] = frozenset({".mov", ".m4v", ".webm", ".mkv"})
    mp4_suffix: str = ".mp4"
    copied_video: frozenset[str] = frozenset({"h264"})
    copied_audio: frozenset[str] = frozenset({"aac", "mp3"})
    video_mp4_crf: int = 17
    video_mp4_audio_bitrate: str = "192k"

    @property
    def copyable_suffixes(self) -> frozenset[str]:
        return self.convertible_suffixes | self.fittable_suffixes


@lru_cache(maxsize=1)
def media_constants() -> MediaConstants:
    return MediaConstants()
