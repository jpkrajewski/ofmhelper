# Copyright (C) 2026 jpkrajewski

from functools import lru_cache
from pathlib import Path
from types import MappingProxyType

from pydantic import TypeAdapter

from ofmhelpers.features.generate.legacy import LegacyTool


@lru_cache(maxsize=1)
def legacy_tools() -> MappingProxyType[str, LegacyTool]:
    raw = Path(__file__).with_name("legacy_tools.json").read_text(encoding="utf-8")
    rows = TypeAdapter(dict[str, LegacyTool]).validate_json(raw)
    return MappingProxyType(rows)
