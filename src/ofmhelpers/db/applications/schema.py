# Copyright (C) 2026 jpkrajewski

from datetime import UTC, datetime

from pydantic import BaseModel, computed_field, field_validator, model_validator

from ofmhelpers.db.applications.constants import applications_constants


class ApplicationFields(BaseModel):
    first_name: str
    last_name: str
    email: str
    phone: str = ""
    telegram_handle: str = ""
    instagram_handle: str = ""
    monthly_revenue: str = ""
    experience_level: str = ""
    goals: str = ""


class ApplicationForm(ApplicationFields):
    @field_validator("*", mode="after")
    @classmethod
    def _strip(cls, v: str) -> str:
        return v.strip()

    @field_validator("first_name", "last_name", mode="after")
    @classmethod
    def _required(cls, v: str) -> str:
        if not v:
            msg = "must not be blank"
            raise ValueError(msg)
        return v

    @field_validator("email", mode="after")
    @classmethod
    def _looks_like_an_address(cls, v: str) -> str:
        local, _, domain = v.partition("@")
        if not local or "." not in domain:
            msg = "must be an email address"
            raise ValueError(msg)
        return v

    @model_validator(mode="after")
    def _one_direct_channel(self) -> ApplicationForm:
        if not self.phone and not self.telegram_handle:
            msg = "give a phone number or a Telegram handle"
            raise ValueError(msg)
        return self

    def spam_reason(self) -> str | None:
        values = self.model_dump()
        if any(applications_constants().link.search(v) for v in values.values()):
            return "a link in a field"
        checks = (
            ("telegram_handle", applications_constants().telegram),
            ("instagram_handle", applications_constants().instagram),
            ("phone", applications_constants().phone),
        )
        for field, pattern in checks:
            value = values[field]
            if value and not pattern.fullmatch(value):
                return f"{field} is not one"
        if (
            self.phone
            and sum(c.isdigit() for c in self.phone)
            > applications_constants().max_phone_digits
        ):
            return "phone is not one"
        if (
            max(len(self.first_name), len(self.last_name))
            > applications_constants().max_name
        ):
            return "name too long"
        if len(self.goals) > applications_constants().max_goals:
            return "goals too long"
        return None


class Application(ApplicationFields):
    id: str
    created_at: float

    @computed_field  # type: ignore[prop-decorator]
    @property
    def created_at_display(self) -> str:
        return datetime.fromtimestamp(self.created_at, UTC).strftime(
            "%Y-%m-%d %H:%M UTC",
        )
