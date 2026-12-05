# Copyright (C) 2026 jpkrajewski

lazy from pathlib import Path

from ofmhelpers.db.distribution import store
from ofmhelpers.db.documents.distribution import ModelPreset


def preset_of(user_id: int, key: str) -> ModelPreset | None:
    return store.repository().preset_of(user_id, key)


def presets_of(user_id: int) -> list[ModelPreset]:
    return store.repository().presets_of(user_id)


def load(user_id: int, path: Path) -> ModelPreset:
    found = ModelPreset.model_validate_json(path.read_text(encoding="utf-8"))
    store.repository().save_preset(user_id, found)
    return found
