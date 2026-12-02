# Copyright (C) 2026 jpkrajewski

import math
import mmap
import random
lazy from pathlib import Path

from ofmhelpers.media.capcut import SourceInfo, probe
from ofmhelpers.media.ffmpeg import binary, run
from ofmhelpers.media.mov_atoms import (
    Atom,
    duration,
    read_moov,
    set_duration,
    set_times,
    top_level,
)
from ofmhelpers.media.recorder import atoms, sample_entries, sample_tables
from ofmhelpers.media.recorder.constants import recorder_constants
from ofmhelpers.media.size import Size
lazy from ofmhelpers.media.recorder.models import DeviceProfile, Recording, TimingPlan


def frame_size(profile: DeviceProfile, src: SourceInfo) -> Size:
    w, h = profile.video.width, profile.video.height
    if src.height >= src.width:
        return Size(width=w, height=h)
    return Size(width=h, height=w)


def _timing_filters(profile: DeviceProfile, plan: TimingPlan) -> str:
    dropped = "+".join(f"eq(n,{i})" for i in plan.dropped) or "0"
    nudged = "+".join(f"gte(N,{i})" for i in plan.nudges) or "0"
    return (
        f"select='not({dropped})',"
        f"settb=1/{profile.video.timescale},"
        f"setpts='PTS+({nudged})',"
    )


def _video_filter(
    profile: DeviceProfile,
    src: SourceInfo,
    plan: TimingPlan,
    *,
    mirror: bool,
) -> str:
    video = profile.video
    size = frame_size(profile, src)
    w, h = size.width, size.height
    return (
        ("hflip," if mirror else "")
        + f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},"
        f"fps={video.fps},"
        + _timing_filters(profile, plan)
        + "zscale=tin=bt709:pin=bt709:min=bt709:"
        f"t={video.color_transfer}:p={video.color_primaries}:m={video.color_space}:r={video.color_range}:"
        f"npl={video.sdr_white_nits},"
        f"format={video.pix_fmt}"
    )


def _audio_filter(profile: DeviceProfile, src: SourceInfo) -> str:
    rate = profile.audio.sample_rate
    total = (
        math.ceil(src.duration * rate / recorder_constants().aac_frame)
        * recorder_constants().aac_frame
    )
    return f"aresample={rate},apad=whole_len={total},atrim=end_sample={total}"


def encode_args(
    profile: DeviceProfile,
    src: SourceInfo,
    plan: TimingPlan,
    *,
    mirror: bool = False,
) -> list[str]:
    v, a = profile.video, profile.audio
    level = v.level / recorder_constants().level_idc_per_level
    x265 = (
        f"info=0:fps={v.fps}:level-idc={level:g}:bframes={v.b_frames}:"
        f"keyint={v.gop_size}:open-gop=0:high-tier=0:"
        f"colorprim={v.color_primaries}:transfer={v.color_transfer}:"
        f"colormatrix={v.color_space}:range=limited:chromaloc=0"
    )
    return [
        "-vf",
        _video_filter(profile, src, plan, mirror=mirror),
        "-fps_mode",
        "passthrough",
        "-c:v",
        "libx265",
        *(["-preset", v.x265_preset] if v.x265_preset else []),
        "-profile:v",
        v.profile,
        "-b:v",
        f"{v.bitrate_kbps}k",
        "-maxrate:v",
        f"{int(v.bitrate_kbps * recorder_constants().maxrate_factor)}k",
        "-bufsize:v",
        f"{v.bitrate_kbps * recorder_constants().bufsize_factor}k",
        "-x265-params",
        x265,
        "-bsf:v",
        f"setts=pts=PTS:dts=DTS:duration={plan.last_frame_ticks}",
        "-tag:v",
        v.codec_tag,
        "-colorspace",
        v.color_space,
        "-color_primaries",
        v.color_primaries,
        "-color_trc",
        v.color_transfer,
        "-color_range",
        v.color_range,
        "-video_track_timescale",
        str(v.timescale),
        *(["-af", _audio_filter(profile, src)] if src.has_audio else []),
        "-c:a",
        a.codec,
        "-b:a",
        f"{a.bitrate_kbps}k",
        "-ar",
        str(a.sample_rate),
        "-ac",
        str(a.channels),
        "-movie_timescale",
        str(profile.container.movie_timescale),
        "-chunk_duration",
        str(profile.container.chunk_duration_ms * 1000),
        *(["-movflags", "+negative_cts_offsets"] if v.negative_cts_offsets else []),
        "-map_metadata",
        "-1",
        "-metadata:s:v:0",
        f"encoder={v.compressor_name}",
        "-fflags",
        "+bitexact",
        "-flags:v",
        "+bitexact",
        "-flags:a",
        "+bitexact",
    ]


def _handler_kind(trak: Atom) -> str:
    mdia = trak.child(b"mdia")
    hdlr = mdia.child(b"hdlr") if mdia else None
    return hdlr.payload[8:12].decode("latin-1") if hdlr else ""


class _Retagger:
    def __init__(
        self,
        profile: DeviceProfile,
        recording: Recording,
        size: Size,
    ) -> None:
        self.profile = profile
        self.recording = recording
        self.size = size
        self.end = int(recording.end.timestamp())
        self.handler_names = {
            "vide": profile.handlers.video,
            "soun": profile.handlers.audio,
        }

    def moov(self, moov: Atom) -> Atom:
        self.length = min(
            duration(tkhd)
            for trak in moov.all(b"trak")
            if (tkhd := trak.child(b"tkhd")) is not None
        )
        children: list[Atom] = []
        for atom in moov.children or []:
            if atom.type == b"udta":
                continue
            if atom.type == b"mvhd":
                set_times(atom, self.end)
                set_duration(atom, self.length)
            children.append(self.trak(atom) if atom.type == b"trak" else atom)
        movie_meta = atoms.meta(self.profile.movie_keys, self.recording)
        if movie_meta is not None:
            children.append(movie_meta)
        return Atom(type=b"moov", children=children)

    def trak(self, trak: Atom) -> Atom:
        kind = _handler_kind(trak)
        children: list[Atom] = []
        for atom in trak.children or []:
            if atom.type == b"tkhd":
                set_times(atom, self.end)
                set_duration(atom, self.length)
            if atom.type == b"edts" and (elst := atom.child(b"elst")) is not None:
                set_duration(elst, self.length)
            children.append(self.mdia(atom, kind) if atom.type == b"mdia" else atom)
            if atom.type == b"tkhd" and kind == "vide":
                children.append(atoms.track_aperture(self.size.width, self.size.height))
        if kind == "vide":
            track_meta = atoms.meta(self.profile.video_track_keys, self.recording)
            if track_meta is not None:
                children.append(track_meta)
        return Atom(type=b"trak", children=children)

    def mdia(self, mdia: Atom, kind: str) -> Atom:
        children_2 = []
        for child in mdia.children or []:
            children_2.append(self.mdia_child(child, kind))
        return Atom(
            type=b"mdia",
            children=children_2,
        )

    def mdia_child(self, atom: Atom, kind: str) -> Atom:
        if atom.type == b"mdhd":
            set_times(atom, self.end)
            payload = atom.payload
            lang = atoms.pack_language(self.profile.handlers.media_language)
            return Atom(
                type=b"mdhd",
                payload=payload[: recorder_constants().mdhd_lang_offset]
                + lang.to_bytes(2, "big")
                + payload[recorder_constants().mdhd_lang_offset + 2 :],
            )
        if atom.type == b"hdlr" and kind in self.handler_names:
            return atoms.media_handler(self.profile, kind, self.handler_names[kind])
        if atom.type == b"minf":
            swaps = {
                b"vmhd": atoms.video_media_header(self.profile),
                b"hdlr": atoms.data_handler(self.profile),
                b"dinf": atoms.data_information(self.profile),
            }
            children_2 = []
            for child in atom.children or []:
                children_2.append(
                    self.stbl(child, kind)
                    if child.type == b"stbl"
                    else swaps.get(child.type, child),
                )
            return Atom(
                type=b"minf",
                children=children_2,
            )
        return atom

    def stbl(self, stbl: Atom, kind: str) -> Atom:
        children = []
        for child in stbl.children or []:
            children.append(
                sample_entries.stsd(child, kind, self.profile)
                if child.type == b"stsd"
                else child,
            )
        if kind == "vide":
            tables = sample_tables.SampleTables.from_stbl(stbl)
            children += [
                sample_tables.sync_group_description(
                    self.profile.video.encoded_sync_nal_unit_type,
                ),
                sample_tables.sync_sample_to_group(tables),
                sample_tables.cslg(tables),
            ]
        return Atom(type=b"stbl", children=sample_tables.ordered(children))


def record(
    src: Path,
    dst: Path,
    profile: DeviceProfile,
    recording: Recording,
    timeout_s: int,
) -> None:
    info = probe(src, timeout_s)
    recording.duration_s = info.duration
    frames = math.ceil(info.duration * profile.video.fps)
    plan = profile.video.timing.plan(random.Random(recording.seed), frames)
    run(
        [
            binary("ffmpeg"),
            "-y",
            "-loglevel",
            "error",
            "-i",
            str(src),
            "-map",
            "0:v:0",
            "-map",
            "0:a:0?",
            *encode_args(profile, info, plan, mirror=recording.mirror),
            "-f",
            "mov",
            str(dst),
        ],
        timeout_s,
    )
    moov = read_moov(dst)
    if top_level(dst)[-1].kind != b"moov":
        msg = f"{dst.name}: moov is not the last atom, cannot rewrite it"
        raise RuntimeError(msg)
    new_moov = _Retagger(profile, recording, frame_size(profile, info)).moov(moov.atom)
    with dst.open("r+b") as f:
        f.seek(moov.offset)
        f.write(new_moov.to_bytes())
        f.truncate()
    with dst.open("r+b") as f, mmap.mmap(f.fileno(), 0) as m:
        minor = profile.container.minor_version.to_bytes(4, "big")
        start = recorder_constants().ftyp_minor_offset
        m[start : start + 4] = minor
