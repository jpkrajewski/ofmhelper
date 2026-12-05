# Copyright (C) 2026 jpkrajewski

from abc import ABC, abstractmethod
from datetime import UTC, datetime
from typing import override

from pydantic import AwareDatetime, BaseModel, Field, JsonValue, field_validator

from ofmhelpers.db.documents.short_links import Usage
from ofmhelpers.db.short_links.catalog.schema import RemoteLink
from ofmhelpers.integrations.short_links.providers.base import (
    RequestHeaders,
    WireModel,
)
from ofmhelpers.integrations.short_links.providers.constants import BouncyField


class BouncyHeaders(RequestHeaders):
    authorization: str = Field(serialization_alias="Authorization")


class BouncyCreate(BaseModel):
    url: str
    slug: str
    domain: str
    behavior: str | None = None


class BouncyAdultUpdate(BaseModel):
    force_adult_warning: bool = Field(
        default=True,
        serialization_alias=BouncyField.FORCE_ADULT_WARNING,
    )
    adult_content_checkpoint: bool = Field(
        default=True,
        serialization_alias=BouncyField.ADULT_CONTENT_CHECKPOINT,
    )


class BouncyDestinationUpdate(BouncyAdultUpdate):
    destination: str = Field(serialization_alias=BouncyField.DESTINATION)


class BouncyUpdated(WireModel):
    updated_fields: list[str] = Field(alias="updatedFields")


class BouncyTimestamp(WireModel):
    seconds: int = Field(alias="_seconds")
    nanoseconds: int = Field(alias="_nanoseconds")


class BouncyLinkFields(WireModel, ABC):
    id: str
    slug: str
    domain: str
    destination: str
    url: str
    is_active: bool = Field(alias="isActive")

    @abstractmethod
    def made_at(self) -> float: ...

    def remote(self, *, adult: bool | None = None) -> RemoteLink:
        return RemoteLink(
            remote_id=self.id,
            slug=self.slug,
            domain=self.domain,
            url=self.url,
            destination=self.destination,
            active=self.is_active,
            adult=adult,
            created_at=self.made_at(),
        )


class BouncyLink(BouncyLinkFields):
    created_at: BouncyTimestamp = Field(alias="createdAt")
    updated_at: BouncyTimestamp = Field(alias="updatedAt")

    @override
    def made_at(self) -> float:
        return float(self.created_at.seconds)

    @classmethod
    def listed_remote(cls, row: JsonValue) -> RemoteLink:
        return cls.model_validate(row).remote()


class BouncyMadeLink(BouncyLinkFields):
    created_at: AwareDatetime = Field(alias="createdAt")

    @override
    def made_at(self) -> float:
        return self.created_at.timestamp()


class BouncyCreated(WireModel):
    data: BouncyMadeLink


class BouncyMadeId(WireModel):
    id: str


class BouncyMade(WireModel):
    data: BouncyMadeId


class BouncyPagination(WireModel):
    has_more: bool = Field(alias="hasMore")


class BouncyLinks(WireModel):
    data: list[JsonValue]
    pagination: BouncyPagination


class BouncyLinkLimits(WireModel):
    active: int
    total: int
    active_limit: int = Field(alias="activeLimit")
    total_limit: int = Field(alias="totalLimit")

    @staticmethod
    def _limit(value: int) -> int | None:
        return None if value < 0 else value

    def usage(self) -> Usage:
        return Usage(
            used=self.total,
            limit=self._limit(self.total_limit),
            active=self.active,
            active_limit=self._limit(self.active_limit),
        )


class BouncyLimitsData(WireModel):
    links: BouncyLinkLimits


class BouncyLimits(WireModel):
    data: BouncyLimitsData


class Bucket(WireModel):
    date: str
    views: int = 0
    clicks: int = 0

    @staticmethod
    def _hour_of(label: str) -> datetime:
        if len(label) > len("YYYY-MM-DD"):
            return datetime.strptime(label[:13], "%Y-%m-%d %H").replace(tzinfo=UTC)
        return datetime.fromisoformat(label[:10]).replace(tzinfo=UTC)

    @field_validator("date")
    @classmethod
    def _readable_label(cls, label: str) -> str:
        cls._hour_of(label)
        return label

    def hour(self) -> datetime:
        return self._hour_of(self.date)


class BouncyAnalytics(WireModel):
    daily_views: list[Bucket] = Field(alias="dailyViews")
