# Copyright (C) 2026 jpkrajewski

from pydantic import BaseModel

from ofmhelpers.config import settings
from ofmhelpers.db.users.store import refresh_token
from ofmhelpers.features.clone_pricing.constants import clone_pricing_constants
from ofmhelpers.features.clone_pricing.targets import clone_targets, offered_resolutions
from ofmhelpers.features.generate.choices import provider_choices
from ofmhelpers.features.generate.constants import generate_constants
from ofmhelpers.features.generate.providers import start_provider
from ofmhelpers.features.storage.schema import DriveSpace
from ofmhelpers.integrations.ai_providers.schema import ProviderChoice
from ofmhelpers.media.exports import Export, exports
lazy from ofmhelpers.features.storage.service import StorageServiceSpace


class FormView(BaseModel):
    providers: list[ProviderChoice]
    selected_provider: str
    default_prompt: str
    default_resolution: str
    resolutions: list[str]
    max_images: int
    max_links: int
    live_poll_s: int
    exports: list[Export]
    default_export: str
    default_mirror: bool
    drive_ready: bool
    drive_space: DriveSpace | None
    reel_mb: int


def form_view(actor: str, user_id: int, space: StorageServiceSpace) -> FormView:
    targets = []
    for name, target in clone_targets().items():
        if target.price and target.price.billable:
            targets.append(name)
    return FormView(
        providers=provider_choices(targets),
        selected_provider=start_provider(
            actor,
            generate_constants().clone_tasks,
            targets,
        ),
        default_prompt=settings.web.clone_default_prompt,
        default_resolution=clone_pricing_constants().default_resolution,
        resolutions=offered_resolutions(),
        max_images=settings.web.clone_max_images,
        max_links=settings.clone_links.max_links,
        live_poll_s=settings.web.gallery_live_poll_s,
        exports=list(exports().values()),
        default_export=settings.exports.default,
        default_mirror=settings.exports.mirror,
        drive_ready=bool(refresh_token(user_id)),
        drive_space=space.cached(),
        reel_mb=settings.clone_links.reel_mb,
    )
