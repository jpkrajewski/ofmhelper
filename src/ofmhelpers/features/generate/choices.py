# Copyright (C) 2026 jpkrajewski

from ofmhelpers.integrations.ai_providers.catalog import catalog
from ofmhelpers.integrations.ai_providers.registry import ProviderFactory
from ofmhelpers.integrations.ai_providers.schema import (
    ModelChoice,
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
    choices: list[ModelChoice] = []
    for spec in catalog().values():
        choices.append(ModelChoice.model_validate(spec, from_attributes=True))
    return choices
