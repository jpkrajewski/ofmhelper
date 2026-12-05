# Copyright (C) 2026 jpkrajewski

from functools import lru_cache

from pydantic import TypeAdapter

from ofmhelpers.features.assets.schema import ManifestEntry


@lru_cache(maxsize=1)
def manifest_adapter() -> TypeAdapter[list[ManifestEntry]]:
    return TypeAdapter(list[ManifestEntry])
