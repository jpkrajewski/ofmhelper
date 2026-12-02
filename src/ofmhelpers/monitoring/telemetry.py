# Copyright (C) 2026 jpkrajewski

import contextvars
import gc
import logging
import os
import threading
import weakref
from datetime import date
from typing import Any, override
lazy from collections.abc import Callable, Mapping

import logfire
from logfire._internal.exporters.otlp import _DISK_RETRYERS, OTLPExporterHttpSession
from logfire._internal.http_transport import install_connection_policy
from opentelemetry.sdk.trace import Event, SpanProcessor
from pydantic import BaseModel, Field, model_serializer
lazy from fastapi import FastAPI, Request, WebSocket
lazy from opentelemetry.context import Context
lazy from opentelemetry.instrumentation.utils import unwrap
lazy from opentelemetry.sdk.trace import ReadableSpan, Span
lazy from opentelemetry.util.types import AttributeValue
lazy from sqlalchemy.engine import Engine

from ofmhelpers.config import settings
from ofmhelpers.monitoring.constants import monitoring_constants
from ofmhelpers.redact import redact

logger = logging.getLogger(__name__)


class LoggedFields(BaseModel): ...


_configured = threading.Event()


class SpanAttributes(BaseModel):
    values: dict[str, Any] = Field(default_factory=dict)

    @model_serializer
    def _as_given(self) -> dict[str, Any]:
        return dict(self.values)


def enabled() -> bool:
    return settings.telemetry.token is not None


def configure_telemetry(service: str) -> None:
    if _configured.is_set():
        return
    telemetry = settings.telemetry
    logfire.configure(
        token=telemetry.token.get_secret_value() if telemetry.token else None,
        send_to_logfire=telemetry.token is not None,
        service_name=service,
        service_version=telemetry.release,
        environment=settings.infra.environment,
        console=False,
        additional_span_processors=[_Redactor()],
    )
    _renew_connections_at_fork()
    logfire.instrument_sqlalchemy()
    _drop_connect_spans()
    logfire.instrument_requests()
    logfire.instrument_httpx()
    _configured.set()


def in_this_trace[A, T](fn: Callable[[A], T]) -> Callable[[A], T]:
    context = contextvars.copy_context()

    def call(item: A) -> T:
        return context.copy().run(fn, item)

    return call


def flush_telemetry() -> None:
    if not enabled():
        return
    limit_s = settings.telemetry.flush_timeout_s
    flush = threading.Thread(
        target=logfire.force_flush,
        kwargs={"timeout_millis": int(limit_s * 1000)},
        name="telemetry-flush",
        daemon=True,
    )
    flush.start()
    flush.join(limit_s)
    if flush.is_alive():
        logger.warning("telemetry not sent within %.1f s, going on without it", limit_s)


def _renew_connections_at_fork() -> None:
    sessions = weakref.WeakSet(
        o for o in gc.get_objects() if isinstance(o, OTLPExporterHttpSession)
    )
    if sessions:
        os.register_at_fork(after_in_child=lambda: _renew_connections(sessions))


def _renew_connections(sessions: weakref.WeakSet[OTLPExporterHttpSession]) -> None:
    for kept in _DISK_RETRYERS:
        retryer = kept()
        if retryer is not None:
            retryer.thread = None
    for session in sessions:
        install_connection_policy(session)
        try:
            del session.retryer
        except AttributeError:  # silent: no retryer was made before the fork
            continue


def _drop_connect_spans() -> None:
    unwrap(Engine, "connect")


def instrument_app(app: FastAPI) -> None:
    logfire.instrument_fastapi(
        app,
        excluded_urls="/health,/static/.*,/chatting/fanvue/callback",
        request_attributes_mapper=lambda request, attributes: _request_attributes(
            request,
            attributes,
        ).model_dump(),
    )


def _request_attributes(
    _request: Request | WebSocket,
    attributes: dict[str, Any],
) -> SpanAttributes:
    values = attributes.get("values") or {}
    errors = attributes.get("errors") or []
    items = []
    for error in errors:
        mapping = {}
        for key, value in error.items():
            if key != "input":
                mapping[key] = value
        items.append(mapping)
    return SpanAttributes(
        values={
            **attributes,
            "values": _logged_arguments(values).model_dump(),
            "errors": items,
        },
    )


def _logged_arguments(values: Mapping[str, Any]) -> SpanAttributes:
    logged: dict[str, Any] = {}
    for name, value in values.items():
        if isinstance(value, LoggedFields):
            logged.update(_logged_arguments(dict(value)).values)
        elif name in monitoring_constants().logged_arguments and _is_plain(value):
            logged[name] = value
        else:
            logged[name] = monitoring_constants().hidden
    return SpanAttributes(values=logged)


type _RequestValue = (
    str
    | int
    | float
    | date
    | bytes
    | BaseModel
    | list[_RequestValue]
    | tuple[_RequestValue, ...]
    | None
)


def _is_plain(value: _RequestValue) -> bool:
    if isinstance(value, list | tuple):
        return all(_is_plain(item) for item in value)
    return value is None or isinstance(value, str | int | float | date)


def _masked(value: AttributeValue) -> AttributeValue:
    if isinstance(value, str):
        return redact(value)
    if isinstance(value, tuple):
        return tuple(map(_masked, value))
    return value


def _masked_attributes(attributes: Mapping[str, Any] | None) -> SpanAttributes:
    values_2 = {}
    for name, value in (attributes or {}).items():
        values_2[name] = _masked(value)
    return SpanAttributes(
        values=values_2,
    )


class _Redactor(SpanProcessor):
    @override
    def on_start(
        self,
        span: Span,
        parent_context: Context | None = None,
    ) -> None:
        attributes = span.attributes or {}
        for name, value in _masked_attributes(attributes).values.items():
            if value != attributes[name]:
                span.set_attribute(name, value)

    @override
    def on_end(self, span: ReadableSpan) -> None:
        span._attributes = _masked_attributes(span.attributes).model_dump()  # noqa: SLF001
        span._events = tuple(  # noqa: SLF001
            Event(
                event.name,
                _masked_attributes(event.attributes).model_dump(),
                event.timestamp,
            )
            for event in span.events
        )


def logfire_handler() -> logging.Handler:
    if not enabled() or not _configured.is_set():
        return logging.NullHandler()
    return logfire.LogfireLoggingHandler()
