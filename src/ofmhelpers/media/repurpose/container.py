# Copyright (C) 2026 jpkrajewski

import mmap
lazy from pathlib import Path

from ofmhelpers.media.repurpose.constants import repurpose_constants
lazy from ofmhelpers.media.repurpose.devices import Patches


def _find(m: mmap.mmap, needle: bytes, start: int = 0) -> int:
    find = m.find(needle, start)
    if find < 0:
        msg = f"{needle!r} not found in the output"
        raise ValueError(msg)
    return find


def rename_key(m: mmap.mmap, placeholder: str, real: str) -> None:
    if len(placeholder) != len(real):
        msg = f"key rename must keep the length: {placeholder!r} -> {real!r}"
        raise ValueError(msg)
    start = _find(m, b"mdta" + placeholder.encode()) + len(b"mdta")
    m[start : start + len(real)] = real.encode()


def blank_compressor_name(m: mmap.mmap) -> None:
    stsd = _find(m, b"stsd")
    for entry_type in repurpose_constants().video_entries:
        entry = m.find(entry_type, stsd)
        if entry >= 0:
            start = (
                entry + len(entry_type) + repurpose_constants().compressor_name_offset
            )
            m[start : start + repurpose_constants().compressor_name_len] = bytes(
                repurpose_constants().compressor_name_len,
            )
            return
    msg = "no video sample entry after stsd"
    raise ValueError(msg)


def patch(path: Path, patches: Patches) -> None:
    if not patches.rename_keys and not patches.blank_compressor_name:
        return
    with path.open("r+b") as f, mmap.mmap(f.fileno(), 0) as m:
        for placeholder, real in patches.rename_keys.items():
            rename_key(m, placeholder, real)
        if patches.blank_compressor_name:
            blank_compressor_name(m)
