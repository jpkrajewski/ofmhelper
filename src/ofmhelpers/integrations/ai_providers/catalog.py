# Copyright (C) 2026 jpkrajewski

import json
from functools import lru_cache
from types import MappingProxyType

from pydantic import TypeAdapter

from ofmhelpers.integrations.ai_providers.spec import ModelSpec
lazy from ofmhelpers.integrations.ai_providers.registry import ProviderFactory
lazy from ofmhelpers.integrations.ai_providers.schema import OutputKind


@lru_cache(maxsize=1)
def catalog() -> MappingProxyType[str, ModelSpec]:
    adapter = TypeAdapter(list[ModelSpec])
    specs: dict[str, ModelSpec] = {}
    for cls in ProviderFactory().classes().values():
        entries = json.loads(cls.catalog_path().read_text(encoding="utf-8"))
        rows = []
        for entry in entries:
            rows.append({**entry, "provider": cls.name})
        for spec in adapter.validate_python(rows):
            specs[spec.key] = spec
    return MappingProxyType(specs)


def get_spec(key: str) -> ModelSpec:
    try:
        return catalog()[key]
    except KeyError:
        msg = f"Unknown model: {key}"
        raise KeyError(msg) from None


def models_for(provider: str, kind: OutputKind | None = None) -> list[ModelSpec]:
    specs_2: list[ModelSpec] = []
    for spec in catalog().values():
        if spec.provider == provider and (kind is None or spec.kind == kind):
            specs_2.append(spec)
    return specs_2
