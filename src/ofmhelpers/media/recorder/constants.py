# Copyright (C) 2026 jpkrajewski

from functools import lru_cache

from pydantic import BaseModel, ConfigDict


class RecorderConstants(BaseModel):
    model_config = ConfigDict(frozen=True)

    key_namespace: bytes = b"mdta"
    self_reference: int = 1
    maxrate_factor: float = 1.5
    bufsize_factor: int = 2
    aac_frame: int = 1024
    level_idc_per_level: int = 30
    ftyp_minor_offset: int = 12
    mdhd_lang_offset: int = 20
    stsd_header: int = 8
    data_reference_index: int = 1
    video_fixed: int = 78
    kept_video_boxes: tuple[bytes, ...] = (b"hvcC", b"colr")
    object_type_aac: int = 0x40
    stream_type_audio: int = 0x05
    sl_predefined_mp4: int = 2
    aac_sample_rates: tuple[int, ...] = (
        96000,
        88200,
        64000,
        48000,
        44100,
        32000,
        24000,
        22050,
    )
    aac_profiles: dict[str, int] = {"LC": 2}
    compression_id_vbr: int = -2
    aac_frame_samples: int = 1024
    sample_size_bits: int = 16
    sync: bytes = b"sync"
    stbl_order: tuple[bytes, ...] = (
        b"stsd",
        b"sgpd",
        b"sbgp",
        b"stts",
        b"ctts",
        b"cslg",
        b"stss",
        b"sdtp",
        b"stsc",
        b"stsz",
        b"co64",
        b"stco",
    )


@lru_cache(maxsize=1)
def recorder_constants() -> RecorderConstants:
    return RecorderConstants()
