# Copyright (C) 2026 jpkrajewski

from typing import Any

from pydantic import BaseModel

from ofmhelpers.config import settings
from ofmhelpers.features.generate.choices import model_choices, provider_choices
from ofmhelpers.features.generate.constants import generate_constants
from ofmhelpers.features.generate.providers import start_provider
from ofmhelpers.integrations.ai_providers.schema import ProviderChoice


class FormView(BaseModel):
    providers: list[ProviderChoice]
    selected_provider: str
    models: list[dict[str, Any]]
    live_poll_s: int
    max_batch: int


def form_view(actor: str) -> FormView:
    providers = provider_choices()
    names = []
    for provider in providers:
        names.append(provider.name)
    models_2 = []
    for choice in model_choices():
        models_2.append(choice.model_dump())
    return FormView(
        providers=providers,
        selected_provider=start_provider(actor, generate_constants().tasks, names),
        models=models_2,
        live_poll_s=settings.web.gallery_live_poll_s,
        max_batch=settings.aigen.max_batch,
    )
