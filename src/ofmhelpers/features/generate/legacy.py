# Copyright (C) 2026 jpkrajewski

from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_serializer

lazy from ofmhelpers.db.jobs.schema import Job


class AiParams(BaseModel):
    model: str
    values: dict[str, Any]

    @model_serializer
    def _as_stored(self) -> dict[str, Any]:
        return {"model": self.model, **self.values}


class ModelPick(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    variant_field: str
    default_variant: str
    references_field: str
    with_references: str
    without_references: str

    def key(self, template: str, job: Job) -> str:
        references = job.params.get(self.references_field)
        return template.format(
            variant=job.params.get(self.variant_field, self.default_variant),
            mode=self.with_references if references else self.without_references,
        )


class AsAi(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    model: str
    renames: dict[str, str] = Field(default_factory=dict)
    pick: ModelPick | None = None

    def translate(self, job: Job) -> AiParams:
        key = self.pick.key(self.model, job) if self.pick else self.model
        dropped = self.pick.variant_field if self.pick else None
        values_2 = {}
        for k, v in job.params.items():
            if k != dropped:
                values_2[self.renames.get(k, k)] = v
        return AiParams(
            model=key,
            values=values_2,
        )


class LegacyTool(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    prefix: str
    label: str
    as_ai: AsAi | None = None
