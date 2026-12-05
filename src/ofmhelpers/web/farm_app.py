# Copyright (C) 2026 jpkrajewski

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from starlette.exceptions import HTTPException as StarletteHTTPException

from ofmhelpers.features.farm.errors import EnrolRateLimitedError, EnrolRefusedError
from ofmhelpers.web.middleware.farm_headers import FarmHeadersMiddleware
from ofmhelpers.web.routers import farm_host
lazy from ofmhelpers.features.farm.wiring import Farm


async def _bad_request(_request: Request, _exc: Exception) -> Response:
    return JSONResponse({"error": "bad request"}, status_code=400)


async def _refused(_request: Request, _exc: Exception) -> Response:
    return JSONResponse({"error": "refused"}, status_code=403)


async def _too_many(_request: Request, _exc: Exception) -> Response:
    return JSONResponse(
        {"error": "too many requests"},
        status_code=429,
        headers={"Retry-After": "60"},
    )


async def _http_error(_request: Request, exc: Exception) -> Response:
    if isinstance(exc, StarletteHTTPException):
        return JSONResponse({"error": str(exc.detail)}, status_code=exc.status_code)
    return JSONResponse({"error": "failed"}, status_code=500)


def create_farm_app(farm: Farm) -> FastAPI:
    app = FastAPI(
        title="Farm host",
        openapi_url=None,
        docs_url=None,
        redoc_url=None,
        exception_handlers={
            RequestValidationError: _bad_request,
            EnrolRefusedError: _refused,
            EnrolRateLimitedError: _too_many,
            StarletteHTTPException: _http_error,
        },
    )
    app.state.farm = farm
    app.add_middleware(FarmHeadersMiddleware)
    app.include_router(farm_host.router)
    return app
