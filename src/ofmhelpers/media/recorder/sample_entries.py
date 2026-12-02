# Copyright (C) 2026 jpkrajewski

import struct

from ofmhelpers.media.mov_atoms import Atom, parse
from ofmhelpers.media.recorder.constants import recorder_constants
lazy from ofmhelpers.media.recorder.models import DeviceProfile

_VENDOR = slice(12, 16)
_QUALITY = slice(16, 24)
_ES_DESCR, _DECODER_CONFIG, _DECODER_SPECIFIC, _SL_CONFIG = 3, 4, 5, 6


def _descriptor(tag: int, body: bytes) -> bytes:
    n = len(body)
    length = bytes(
        [
            0x80 | (n >> 21 & 0x7F),
            0x80 | (n >> 14 & 0x7F),
            0x80 | (n >> 7 & 0x7F),
            n & 0x7F,
        ],
    )
    return bytes([tag]) + length + body


def audio_specific_config(profile: DeviceProfile) -> bytes:
    audio = profile.audio
    value = (
        recorder_constants().aac_profiles[audio.profile] << 11
        | recorder_constants().aac_sample_rates.index(audio.sample_rate) << 7
        | audio.channels << 3
    )
    return value.to_bytes(2, "big")


def esds(profile: DeviceProfile) -> Atom:
    audio = profile.audio
    decoder_config = (
        bytes(
            [
                recorder_constants().object_type_aac,
                recorder_constants().stream_type_audio << 2,
            ],
        )
        + audio.buffer_size.to_bytes(3, "big")
        + struct.pack(">II", audio.max_bitrate, audio.avg_bitrate)
        + _descriptor(_DECODER_SPECIFIC, audio_specific_config(profile))
    )
    es = (
        struct.pack(">HB", 0, 0)
        + _descriptor(_DECODER_CONFIG, decoder_config)
        + _descriptor(_SL_CONFIG, bytes([recorder_constants().sl_predefined_mp4]))
    )
    return Atom(type=b"esds", payload=bytes(4) + _descriptor(_ES_DESCR, es))


def audio_entry(profile: DeviceProfile) -> Atom:
    audio = profile.audio
    tag = audio.codec_tag.encode()
    fixed = (
        bytes(6)
        + struct.pack(">H", recorder_constants().data_reference_index)
        + struct.pack(">HH", 1, 0)
        + bytes(4)
        + struct.pack(
            ">HHhH",
            audio.channels,
            recorder_constants().sample_size_bits,
            recorder_constants().compression_id_vbr,
            0,
        )
        + struct.pack(">I", audio.sample_rate << 16)
        + struct.pack(
            ">IIII",
            recorder_constants().aac_frame_samples,
            1,
            audio.channels,
            recorder_constants().sample_size_bits // 8,
        )
    )
    wave = Atom(
        type=b"wave",
        children=[
            Atom(type=b"frma", payload=tag),
            Atom(type=tag, payload=bytes(4)),
            esds(profile),
            Atom(type=bytes(4)),
        ],
    )
    return Atom(type=tag, payload=fixed + wave.to_bytes())


def video_entry(entry: Atom, profile: DeviceProfile) -> Atom:
    body = bytearray(entry.payload[: recorder_constants().video_fixed])
    body[_VENDOR] = bytes(4)
    sample_quality = profile.video.sample_quality
    body[_QUALITY] = struct.pack(">II", sample_quality, sample_quality)
    boxes = {}
    for box in parse(entry.payload[recorder_constants().video_fixed :]):
        boxes[box.type] = box
    kept = b"".join(
        boxes[t].to_bytes() for t in recorder_constants().kept_video_boxes if t in boxes
    )
    return Atom(type=entry.type, payload=bytes(body) + kept)


def stsd(stsd_atom: Atom, kind: str, profile: DeviceProfile) -> Atom:
    header = stsd_atom.payload[: recorder_constants().stsd_header]
    [entry] = parse(stsd_atom.payload[recorder_constants().stsd_header :])
    if kind == "vide":
        entry = video_entry(entry, profile)
    elif kind == "soun":
        entry = audio_entry(profile)
    return Atom(type=b"stsd", payload=header + entry.to_bytes())
