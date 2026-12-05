# Copyright (C) 2026 jpkrajewski

from contextlib import asynccontextmanager
from pathlib import Path
lazy from collections.abc import AsyncIterator

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from starlette.middleware import Middleware
from starlette.middleware.sessions import SessionMiddleware

from ofmhelpers.config import settings
from ofmhelpers.features.fakes import install_fakes
from ofmhelpers.features.farm.loop import HealthLoop
from ofmhelpers.features.farm.wiring import (
    Farm,
    build_cleanup,
    build_farm,
    build_poller,
)
from ofmhelpers.log import configure_logging
from ofmhelpers.monitoring.sentry import configure_sentry
from ofmhelpers.monitoring.telemetry import configure_telemetry, instrument_app
from ofmhelpers.web.exceptions import exception_handlers
from ofmhelpers.web.farm_app import create_farm_app
from ofmhelpers.web.middleware import (
    AuthMiddleware,
    BridgeMiddleware,
    CanonicalHostMiddleware,
    CompressionMiddleware,
    FarmHostMiddleware,
    FrameGuardMiddleware,
    WriteRateLimitMiddleware,
)
from ofmhelpers.web.routers import ROUTERS


def create_app() -> FastAPI:
    configure_telemetry("ascend-web")
    configure_sentry("ascend-web")
    configure_logging()
    install_fakes()
    infra = settings.infra
    farm = build_farm()
    health_loop = HealthLoop(build_poller(), build_cleanup())

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        health_loop.start()
        yield
        health_loop.stop()

    app = FastAPI(
        lifespan=lifespan,
        title="Ascend Global LLC — Content Ops",
        version=settings.telemetry.release,
        debug=infra.debug,
        openapi_url=None if infra.production else "/openapi.json",
        exception_handlers=exception_handlers().handlers,
        middleware=_middleware(farm),
    )
    app.state.farm = farm
    _monitoring(app)
    _routes(app)
    return app


def _middleware(farm: Farm) -> list[Middleware]:
    session = settings.session
    return [
        Middleware(FarmHostMiddleware, farm_app=create_farm_app(farm)),
        Middleware(FrameGuardMiddleware),
        Middleware(BridgeMiddleware),
        Middleware(CanonicalHostMiddleware),
        Middleware(CompressionMiddleware),
        Middleware(
            SessionMiddleware,
            secret_key=session.session_secret,
            session_cookie="ofm_session",
            max_age=session.session_max_age_s,
            https_only=session.session_https_only,
        ),
        Middleware(WriteRateLimitMiddleware),
        Middleware(AuthMiddleware),
    ]


def _monitoring(app: FastAPI) -> None:
    instrument_app(app)


def _routes(app: FastAPI) -> None:
    app.mount(
        "/static",
        StaticFiles(directory=Path(__file__).parent / "static"),
        name="static",
    )
    for router in ROUTERS:
        app.include_router(router)


app = create_app()
