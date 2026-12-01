# Copyright (C) 2026 jpkrajewski

lazy from collections.abc import Mapping
lazy from pathlib import Path

from repo_paths import SRC

from ofmhelpers.integrations.ai_providers.registry import ProviderFactory
from ofmhelpers.integrations.llm.registry import LLMFactory


def _packages_with_a_provider(folder: Path) -> set[str]:
    found: set[str] = set()
    for provider_file in folder.glob("*/provider.py"):
        found.add(provider_file.parent.name)
    return found


def _packages_of(classes: Mapping[str, type]) -> set[str]:
    found: set[str] = set()
    for provider_class in classes.values():
        found.add(provider_class.__module__.split(".")[-2])
    return found


def test_every_ai_provider_package_has_a_class_in_the_registry():
    on_disk = _packages_with_a_provider(SRC / "integrations" / "ai_providers")
    registered = _packages_of(ProviderFactory().classes())

    assert on_disk - registered == set()


def test_every_llm_package_has_a_class_in_the_registry():
    on_disk = _packages_with_a_provider(SRC / "integrations" / "llm")
    registered = _packages_of(LLMFactory().classes())

    assert on_disk - registered == set()
