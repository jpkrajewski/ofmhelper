# Copyright (C) 2026 jpkrajewski

import json
import logging
from pathlib import Path
lazy from collections.abc import Collection

from PIL import Image
from pydantic import BaseModel, Field

from ofmhelpers.media.constants import media_constants

logger = logging.getLogger(__name__)


class CleanManifest(BaseModel):
    entries: dict[str, str] = Field(default_factory=dict)


def _load_manifest(path: Path) -> CleanManifest:
    manifest = path / media_constants().manifest_name
    if not manifest.is_file():
        return CleanManifest()
    return CleanManifest(entries=json.loads(manifest.read_text(encoding="utf-8")))


def _store_manifest(path: Path, manifest: CleanManifest) -> None:
    temp = path / f"{media_constants().manifest_name}.tmp"
    temp.write_text(json.dumps(manifest.entries), encoding="utf-8")
    temp.replace(path / media_constants().manifest_name)


def _next_counter(folder: Path, manifest: CleanManifest) -> int:
    stems: list[str] = []
    for found in folder.iterdir():
        stems.append(found.stem)
    for stored in manifest.entries.values():
        stems.append(Path(stored).stem)
    highest = 0
    for stem in stems:
        number = stem.removeprefix("IMG_")
        if stem.startswith("IMG_") and number.isdigit():
            highest = max(highest, int(number))
    return highest + 1


def _save_clean_png(src: Path, dst: Path) -> None:
    with Image.open(src) as img:
        if img.mode in ("RGBA", "LA", "PA"):
            clean = Image.new("RGBA", img.size)
            clean.paste(img)
        else:
            clean = img.convert("RGB")
    temp = dst.with_name(f"{dst.name}.tmp")
    clean.save(temp, "PNG", optimize=False)
    temp.replace(dst)


def clean_metadata(path: Path, only: Collection[str] | None = None) -> list[Path]:
    path = Path(path)
    manifest = _load_manifest(path)
    entries = manifest.entries
    outputs = set(entries.values())
    counter = _next_counter(path, manifest)

    for src in sorted(path.iterdir()):
        if (
            src.suffix.lower() not in media_constants().supported_extensions
            or src.name in outputs
        ):
            continue
        if only is not None and src.name not in only:
            continue

        if src.name not in entries:
            entries[src.name] = f"IMG_{counter:04d}.png"
            counter += 1
            _store_manifest(path, manifest)
        dst = path / entries[src.name]
        if not dst.is_file():
            _save_clean_png(src, dst)
        src.unlink()
        logger.info("%s -> %s", src.name, dst.name)

    logger.info("done")
    items: list[Path] = []
    for entry in entries.values():
        if (path / entry).is_file():
            items.append(path / entry)
    return items
