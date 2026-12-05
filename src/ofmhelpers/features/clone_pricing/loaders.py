# Copyright (C) 2026 jpkrajewski

from functools import lru_cache
from pathlib import Path
from types import MappingProxyType
lazy from collections.abc import Iterable

from pydantic import TypeAdapter

from ofmhelpers.features.clone_pricing.targets import CloneTarget


@lru_cache(maxsize=1)
def clone_targets() -> MappingProxyType[str, CloneTarget]:
    raw = Path(__file__).with_name("targets.json").read_text(encoding="utf-8")
    rows = TypeAdapter(dict[str, CloneTarget]).validate_json(raw)
    return MappingProxyType(rows)


def offered_resolutions(
    targets: Iterable[CloneTarget] | None = None,
) -> list[str]:
    rows = clone_targets().values() if targets is None else targets
    return list(dict.fromkeys(*row.resolutions for row in rows))
