# Copyright (C) 2026 jpkrajewski

from typing import Self
from urllib.parse import urlsplit

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    RootModel,
    model_validator,
)

from ofmhelpers.db.documents.short_links import Usage
from ofmhelpers.db.short_links.catalog.schema import RemoteLink
from ofmhelpers.integrations.short_links.providers.base import (
    RequestHeaders,
    WireModel,
)
from ofmhelpers.integrations.short_links.providers.constants import OopsiePageType


class OopsieHeaders(RequestHeaders):
    api_key: str = Field(serialization_alias="x-api-key")


class OopsieAnswer(WireModel):
    success: bool
    data: JsonValue = None


class OopsiePageTheme(WireModel, extra="allow"):
    page_type: str
    age_gate: bool
    preferred_public_host: str
    destination_url: str | None = None

    @model_validator(mode="after")
    def _direct_page_has_a_destination(self) -> Self:
        if self.page_type == OopsiePageType.DIRECT and self.destination_url is None:
            msg = "a direct page has no destination_url"
            raise ValueError(msg)
        return self

    @staticmethod
    def _plain(url: str) -> str:
        parts = urlsplit(url.strip())
        return parts._replace(
            scheme=parts.scheme.lower(),
            netloc=parts.netloc.lower(),
            path=parts.path.rstrip("/"),
        ).geturl()

    def points_to(self, destination: str) -> bool:
        if self.destination_url is None:
            return False
        return self._plain(self.destination_url) == self._plain(destination)


class OopsieCreateTheme(OopsiePageTheme):
    deeplink_escape: bool = True
    traffic_source: str = "instagram"


class OopsiePageLink(WireModel):
    url: str
    enabled: bool = True


class OopsieThemed(WireModel):
    theme: OopsiePageTheme


class OopsiePage(OopsieThemed):
    slug: str
    is_active: bool
    created_at: AwareDatetime
    updated_at: AwareDatetime
    links: list[OopsiePageLink]

    def destination(self) -> str:
        theme = self.theme
        if theme.page_type == OopsiePageType.DIRECT and theme.destination_url:
            return theme.destination_url
        for link in self.links:
            if link.enabled:
                return link.url
        msg = f"page {self.slug} sends nowhere: no destination_url, no enabled link"
        raise ValueError(msg)

    @model_validator(mode="after")
    def _page_has_a_destination(self) -> Self:
        self.destination()
        return self

    @classmethod
    def listed_remote(cls, row: JsonValue) -> RemoteLink:
        return cls.model_validate(row).remote()

    def remote(self) -> RemoteLink:
        domain = self.theme.preferred_public_host
        return RemoteLink(
            remote_id=self.slug,
            slug=self.slug,
            domain=domain,
            url=f"https://{domain}/{self.slug}",
            destination=self.destination(),
            active=self.is_active,
            adult=self.theme.age_gate,
            created_at=self.created_at.timestamp(),
        )


class OopsiePages(RootModel[list[JsonValue]]):
    model_config = ConfigDict(hide_input_in_errors=True)


class OopsieCreate(BaseModel):
    slug: str
    display_name: str
    links: list[OopsiePageLink] = Field(default_factory=list)
    is_active: bool = True
    theme: OopsieCreateTheme


class OopsieUsage(WireModel):
    pages_used: int
    is_unlimited: bool
    effective_limit: int | None

    def usage(self) -> Usage:
        return Usage(
            used=self.pages_used,
            limit=None if self.is_unlimited else self.effective_limit,
        )


class OopsieSeries(WireModel):
    slug: str | None = None
    views: list[int]
    clicks: list[int]


class OopsieSlugActivity(WireModel):
    labels: list[str]
    series: OopsieSeries | list[OopsieSeries]

    @model_validator(mode="after")
    def _a_number_per_label(self) -> Self:
        every = self.series if isinstance(self.series, list) else [self.series]
        for item in every:
            if len(item.views) != len(self.labels) or len(item.clicks) != len(
                self.labels,
            ):
                msg = f"series {item.slug} does not have one number per label"
                raise ValueError(msg)
        return self


class OopsieActivity(WireModel):
    per_slug: OopsieSlugActivity | None = Field(default=None, alias="perSlug")
    time_series: OopsieSlugActivity | None = Field(default=None, alias="timeSeries")


class ActivityPoint(BaseModel):
    model_config = ConfigDict(frozen=True)

    label: str
    views: int
    clicks: int


class LinkActivity(BaseModel):
    slug: str
    points: list[ActivityPoint]
