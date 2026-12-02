# Copyright (C) 2026 jpkrajewski

from ofmhelpers.integrations.ai_providers.catalog import catalog
from ofmhelpers.integrations.ai_providers.registry import ProviderFactory
from ofmhelpers.integrations.ai_providers.schema import (
    ModelChoice,
    PromptUse,
    ProviderChoice,
)


def provider_choices(
    names: list[str] | None = None,
    *,
    notices: bool = True,
) -> list[ProviderChoice]:
    classes = ProviderFactory().classes()
    provider_choices_2: list[ProviderChoice] = []
    for name in names or classes.keys():
        provider_choices_2.append(
            ProviderChoice(
                name=name,
                label=classes[name].label,
                needs_key=classes[name].needs_key,
                notice=classes[name].notice() if notices else "",
            ),
        )
    return provider_choices_2


def model_choices() -> list[ModelChoice]:
    return [
        ModelChoice(
            key=spec.key,
            provider=spec.provider,
            label=spec.label,
            family=spec.family,
            kind=spec.kind,
            prompt=(
                PromptUse.REQUIRED
                if "prompt" in spec.required
                else PromptUse.OPTIONAL
                if "prompt" in spec.properties
                else PromptUse.NONE
            ),
            default_prompt=spec.default_prompt,
        )
        for spec in catalog().values()
    ]
