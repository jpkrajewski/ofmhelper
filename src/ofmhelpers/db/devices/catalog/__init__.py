# Copyright (C) 2026 jpkrajewski

from functools import lru_cache
from pathlib import Path
from types import MappingProxyType

from pydantic import BaseModel, ConfigDict, TypeAdapter

from ofmhelpers.db.devices.catalog.schema import (
    CameraLayout,
    Catalog,
    Family,
    Finish,
    LoginService,
    PhoneModel,
    ServiceKind,
    SizeClass,
)
from ofmhelpers.db.tracked_accounts.models import names_of, platform_names
lazy from ofmhelpers.db.cookies.schema import CookieSite

__all__ = [
    "CameraLayout",
    "Catalog",
    "Family",
    "Finish",
    "ListedModel",
    "LoginService",
    "PhoneModel",
    "ServiceKind",
    "SizeClass",
    "catalog",
    "cookie_site",
    "cookie_sites",
    "find_model",
    "get_service",
    "login_username",
    "services",
    "tracked_services",
]


class ListedModel(BaseModel):
    model_config = ConfigDict(frozen=True)

    family: Family
    model: PhoneModel


def _read(name: str) -> str:
    return Path(__file__).with_name(name).read_text(encoding="utf-8")


@lru_cache(maxsize=1)
def services() -> MappingProxyType[str, LoginService]:
    listed = TypeAdapter(list[LoginService]).validate_json(_read("services.json"))
    mapping = {}
    for listed_item in listed:
        mapping[listed_item.key] = listed_item
    return MappingProxyType(mapping)


@lru_cache(maxsize=1)
def tracked_services() -> MappingProxyType[str, LoginService]:
    mapping = {}
    for service in services().values():
        if service.tracked_platform:
            mapping[service.tracked_platform] = service
    return MappingProxyType(
        mapping,
    )


def cookie_site(service: LoginService) -> CookieSite | None:
    if service.cookies is None:
        return None
    return CookieSite(
        key=service.key,
        label=service.label,
        icon_url=service.icon_url,
        domains=service.cookies.domains,
        login=service.cookies.login,
    )


def cookie_sites() -> list[CookieSite]:
    return [site for s in services().values() if (site := cookie_site(s))]


def login_username(service: LoginService, text: str) -> str:
    tracked = service.tracked_platform
    if tracked is not None and tracked in platform_names():
        return names_of(tracked).handle(text)
    name = text.strip()
    if service.kind is not ServiceKind.OTHER:
        name = name.lower()
    if service.kind is ServiceKind.SOCIAL:
        name = name.lstrip("@")
    if not name:
        msg = f"Enter the {service.label} login"
        raise ValueError(msg)
    return name


def get_service(key: str) -> LoginService:
    try:
        return services()[key]
    except KeyError:
        msg = f"Unknown login service: {key}"
        raise ValueError(msg) from None


@lru_cache(maxsize=1)
def catalog() -> Catalog:
    return Catalog.model_validate_json(_read("catalog.json"))


@lru_cache(maxsize=1)
def _models() -> MappingProxyType[str, ListedModel]:
    mapping = {}
    for family in catalog().families:
        for model in family.models:
            mapping[model.id] = ListedModel(family=family, model=model)
    return MappingProxyType(
        mapping,
    )


def find_model(model_id: str) -> ListedModel | None:
    return _models().get(model_id)
