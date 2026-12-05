# Copyright (C) 2026 jpkrajewski

import logging
from pathlib import Path
from typing import Any, override

from pydantic import BaseModel, ConfigDict, JsonValue, SkipValidation, ValidationError
from starlette.datastructures import FormData

from ofmhelpers.cache import enqueue
from ofmhelpers.config import settings
from ofmhelpers.db.documents.jobs import JobPreview
from ofmhelpers.db.jobs.schema import Job, ResultFile
from ofmhelpers.db.jobs.store import create_job, set_job_preview
from ofmhelpers.features.account.keys import Keys
from ofmhelpers.features.assets.manifests import build_ordered_paths
from ofmhelpers.features.assets.store import register_generated_asset
from ofmhelpers.features.generate.constants import generate_constants
from ofmhelpers.features.generate.errors import GenerateRefusedError
from ofmhelpers.features.jobs.runner import run_job
from ofmhelpers.features.jobs.schema import JobsQueued
from ofmhelpers.features.refusals import NotFoundError, input_refused
from ofmhelpers.integrations.ai_providers import runner
from ofmhelpers.integrations.ai_providers.base import uploader
from ofmhelpers.integrations.ai_providers.catalog import catalog, get_spec
from ofmhelpers.integrations.ai_providers.errors import InvalidInputError
from ofmhelpers.integrations.ai_providers.registry import ProviderFactory
from ofmhelpers.integrations.ai_providers.schema import OutputKind
lazy from ofmhelpers.features.assets.models import MediaUpload
lazy from ofmhelpers.integrations.ai_providers.spec import Fields, ModelSpec

logger = logging.getLogger(__name__)

TASK = "ai"


class AiRunForm(BaseModel):
    provider: str
    model: str
    api_key: str = ""
    batch: int = 1


class AiInput(BaseModel, arbitrary_types_allowed=True):
    data: SkipValidation[FormData]
    uploads: dict[str, SkipValidation[list[MediaUpload]]]


class PreparedRun(BaseModel):
    params: dict[str, Any]
    api_key: str
    count: int


def _head(form: FormData) -> AiRunForm:
    try:
        mapping = {}
        for model_field in AiRunForm.model_fields:
            if form.get(model_field) is not None:
                mapping[model_field] = form.get(model_field)
        return AiRunForm.model_validate(
            mapping,
        )
    except ValidationError:
        msg = "Some settings have a value they cannot take"
        raise GenerateRefusedError(msg) from None


def _spec_for(head: AiRunForm) -> ModelSpec:
    spec = catalog().get(head.model)
    if spec is None or spec.provider != head.provider:
        msg = "Unknown model for that provider"
        raise GenerateRefusedError(msg)
    return spec


def _settings(form: FormData, spec: ModelSpec) -> Fields:
    raw = {
        f.name: str(values[-1])
        for f in spec.form_fields
        if (values := form.getlist(f.name))
    }
    with input_refused():
        return spec.parse_form(raw)


class _Media(BaseModel):
    model_config = ConfigDict(frozen=True)
    by_field: dict[str, list[str]]


def _media(form: AiInput, spec: ModelSpec, assets_root: Path, user_id: int) -> _Media:
    media = {}
    for field in spec.media_fields:
        files = form.uploads.get(field.name, [])
        manifest = str(form.data.get(f"{field.name}_manifest") or "[]")
        paths = build_ordered_paths(manifest, files, assets_root, user_id=user_id)
        if paths:
            media[field.name] = paths
    return _Media(by_field=media)


def model_spec(model: str) -> ModelSpec:
    try:
        return get_spec(model)
    except KeyError:
        msg = "Unknown model"
        raise NotFoundError(msg) from None


def prepare_run(form: AiInput, assets_root: Path, user_id: int) -> PreparedRun:
    head = _head(form.data)
    spec = _spec_for(head)
    api_key = Keys.of(user_id).for_run(spec.provider, spec.key, head.api_key)
    if ProviderFactory().provider_class(spec.provider).needs_key and not api_key:
        msg = "API key is required"
        raise GenerateRefusedError(msg)
    try:
        values = _settings(form.data, spec).model_dump()
        values.update(_media(form, spec, assets_root, user_id).by_field)
        spec.check(values)
    except InvalidInputError as exc:
        raise GenerateRefusedError(str(exc)) from None
    largest = settings.aigen.max_batch
    return PreparedRun(
        params={"provider": spec.provider, "model": spec.key, **values},
        api_key=api_key,
        count=max(1, min(head.batch, largest)) if spec.kind == OutputKind.IMAGE else 1,
    )


def start_runs(
    form: AiInput,
    assets_root: Path,
    user_id: int,
    actor: str,
) -> JobsQueued:
    run = prepare_run(form, assets_root, user_id)
    job_ids: list[str] = []
    for _ in range(run.count):
        job_id = create_job(TASK, run.params, actor=actor)
        enqueue(
            run_job,
            (
                job_id,
                run_ai,
                {
                    "job_id": job_id,
                    "api_key": run.api_key,
                    "assets_root": str(assets_root),
                    **run.params,
                },
            ),
        )
        job_ids.append(job_id)
    return JobsQueued(job_ids=job_ids)


def _hosted(urls: list[str]) -> list[str]:
    items: list[str] = []
    for url in urls:
        if url.startswith(("https://", "http://")):
            items.append(url)
    return items


def _hosted_results(remote: list[str], spec: ModelSpec) -> list[ResultFile]:
    result_files: list[ResultFile] = []
    for url in remote:
        result_files.append(
            ResultFile(
                name=url.rsplit("/", 1)[-1].split("?")[0] or spec.kind,
                path=None,
                remote_url=url,
            ),
        )
    return result_files


def _saved_results(
    paths: list[Path],
    remote: list[str],
    assets_root: Path,
) -> list[ResultFile]:
    for path in paths:
        register_generated_asset(path, assets_root)
    result_files: list[ResultFile] = []
    for i, each_path in enumerate(paths):
        result_files.append(
            ResultFile(
                name=each_path.name,
                path=str(each_path),
                remote_url=remote[i] if i < len(remote) else None,
            ),
        )
    return result_files


class _RemotePreview(runner.ResultSink):
    def __init__(self, job_id: str, kind: OutputKind) -> None:
        self.remote: list[str] = []
        self._job_id = job_id
        self._kind = kind

    @override
    def urls(self, urls: list[str]) -> None:
        self.remote.extend(_hosted(urls))
        if self.remote:
            set_job_preview(
                self._job_id,
                JobPreview(remote_url=self.remote[0], kind=self._kind),
            )


class AiCall(BaseModel):
    model_config = ConfigDict(frozen=True)
    provider: str
    model: str
    part: int = 0
    values: dict[str, JsonValue]


def run_ai(  # noqa: PLR0913, PLR0917
    job_id: str,
    api_key: str,
    assets_root: str,
    provider: str,
    model: str,
    part: int = 0,
    **values: JsonValue,
) -> list[ResultFile]:
    call = AiCall(provider=provider, model=model, part=part, values=values)
    return generate_ai(job_id, api_key, assets_root, call)


def generate_ai(
    job_id: str,
    api_key: str,
    assets_root: str,
    call: AiCall,
) -> list[ResultFile]:
    spec = get_spec(call.model)
    client = ProviderFactory().create(call.provider, api_key)
    values = call.values
    sink = _RemotePreview(job_id, spec.kind)
    remote = sink.remote

    try:
        paths = runner.generate(
            client,
            spec,
            lambda: spec.request(values, uploader(client, spec)).model_dump(),
            job_id,
            runner.GenerationRun(part=call.part, sink=sink),
        )
    except Exception:
        if not remote:
            raise
        logger.warning("local download failed, serving %s only", remote, exc_info=True)
        return _hosted_results(remote, spec)
    return _saved_results(paths, remote, Path(assets_root))


def describe(job: Job) -> str:
    spec = catalog().get(str(job.params.get("model")))
    if spec is None:
        return "AI generation"
    return f"{spec.label} · {ProviderFactory().provider_class(spec.provider).label}"


def pending_message(job: Job) -> str:
    spec = catalog().get(str(job.params.get("model")))
    return generate_constants().pending_message[spec.kind if spec else "image"]
