# Copyright (C) 2026 jpkrajewski

from types import MappingProxyType

from ofmhelpers.integrations.ai_providers.apiyi.provider import ApiyiProvider
from ofmhelpers.integrations.ai_providers.constants import ProviderType
from ofmhelpers.integrations.ai_providers.elyum.provider import ElyumProvider
from ofmhelpers.integrations.ai_providers.fake.provider import (
    FakeChaosProvider,
    FakeProvider,
    FakeRedFirstProvider,
)
from ofmhelpers.integrations.ai_providers.higgsfield.provider import HiggsfieldProvider
from ofmhelpers.integrations.ai_providers.kie.provider import KieProvider
from ofmhelpers.integrations.ai_providers.runninghub.provider import RunningHubProvider
lazy from ofmhelpers.integrations.ai_providers.base import Provider


class ProviderFactory:
    def classes(self) -> MappingProxyType[str, type[Provider]]:
        return MappingProxyType(
            {
                ProviderType.KIE: KieProvider,
                ProviderType.HIGGSFIELD: HiggsfieldProvider,
                ProviderType.RUNNINGHUB: RunningHubProvider,
                ProviderType.ELYUM: ElyumProvider,
                ProviderType.APIYI: ApiyiProvider,
                ProviderType.FAKE: FakeProvider,
                ProviderType.FAKE_RED_FIRST: FakeRedFirstProvider,
                ProviderType.FAKE_CHAOS: FakeChaosProvider,
            },
        )

    def names(self) -> list[str]:
        return list(self.classes())

    def provider_class(self, name: str) -> type[Provider]:
        try:
            return self.classes()[name]
        except KeyError:
            msg = f"Unknown AI provider: {name}"
            raise KeyError(msg) from None

    def create(self, name: str, api_key: str) -> Provider:
        return self.provider_class(name)(api_key)
