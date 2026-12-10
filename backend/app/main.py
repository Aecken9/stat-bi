"""StatLens BI API: the FastAPI app, CORS and the contract's error shape.

The routes live in `app.routers`; they answer from NovaCart (`services.bi_queries`) and from
uploaded CSVs (`services.upload_queries`) through the statistical engines.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exception_handlers import http_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from pydantic import ValidationError
from starlette.exceptions import HTTPException

from app.routers import (
    channel_economics,
    dashboard,
    datasets,
    event_impact,
    health,
    insights,
    sql_workbench,
    statlab,
)
from app.routers.common import DatasetNotFoundError
from app.routers.datasets import MOCKS_DIR, UPLOAD_PATH
from app.routers.limits import UploadSizeLimit
from app.routers.registry import UploadRejected
from app.schemas import ErrorCode, ErrorDetail, ErrorResponse
from app.services import InsufficientDataError
from app.services.sql_guard import SqlGuardError
from app.services.sql_workbench import SqlResourceError, SqlTimeoutError, shutdown_pool, warm_pool

__all__ = ["MOCKS_DIR", "app"]


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    """Start one warm SQL Workbench worker; kill every worker on shutdown (no orphans)."""
    warm_pool()
    try:
        yield
    finally:
        shutdown_pool()


app = FastAPI(
    lifespan=lifespan,
    title="StatLens BI API",
    version="0.1.0",
    # One `Filters` type in the generated TypeScript, not `Filters-Input` / `Filters-Output`.
    separate_input_output_schemas=False,
    responses={
        "4XX": {"model": ErrorResponse, "description": "Client error"},
        "5XX": {"model": ErrorResponse, "description": "Server error"},
    },
)
app.add_middleware(UploadSizeLimit, path=UPLOAD_PATH)  # inside CORS, so a 413 keeps its headers
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173"],
    allow_methods=["*"],
    allow_headers=["*"],
)
for module in (
    health,
    datasets,
    dashboard,
    channel_economics,
    insights,
    statlab,
    event_impact,
    sql_workbench,
):
    app.include_router(module.router)


def _error(
    status: int,
    code: ErrorCode,
    message: str,
    *,
    line: int | None = None,
    column: int | None = None,
) -> JSONResponse:
    message = message.encode("utf-8", "backslashreplace").decode()  # it may echo the request
    body = ErrorResponse(error=ErrorDetail(code=code, message=message, line=line, column=column))
    return JSONResponse(status_code=status, content=body.model_dump(exclude_none=True))


@app.exception_handler(RequestValidationError)
async def request_validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
    code: ErrorCode = "upload_invalid" if request.url.path == UPLOAD_PATH else "bad_filter"
    message = "; ".join(
        f"{'.'.join(str(part) for part in error['loc'])}: {error['msg']}" for error in exc.errors()
    )
    return _error(422, code, message)


@app.exception_handler(HTTPException)
async def http_error(request: Request, exc: HTTPException) -> Response:
    # A multipart body that can't be parsed, or is too large, fails before validation.
    if request.url.path == UPLOAD_PATH and exc.status_code in (400, 413):
        return _error(exc.status_code, "upload_invalid", str(exc.detail))
    return await http_exception_handler(request, exc)


@app.exception_handler(UploadRejected)
async def upload_rejected(request: Request, exc: UploadRejected) -> JSONResponse:
    return _error(exc.status, "upload_invalid", str(exc))


@app.exception_handler(DatasetNotFoundError)
async def dataset_not_found(request: Request, exc: DatasetNotFoundError) -> JSONResponse:
    return _error(404, "dataset_not_found", str(exc))


@app.exception_handler(InsufficientDataError)
async def insufficient_data(request: Request, exc: InsufficientDataError) -> JSONResponse:
    return _error(422, "insufficient_data", str(exc))


@app.exception_handler(SqlGuardError)
async def sql_guard_error(request: Request, exc: SqlGuardError) -> JSONResponse:
    return _error(400, exc.code, exc.message, line=exc.line, column=exc.column)


@app.exception_handler(SqlTimeoutError)
async def sql_timeout(request: Request, exc: SqlTimeoutError) -> JSONResponse:
    return _error(408, "sql_timeout", str(exc))


@app.exception_handler(SqlResourceError)
async def sql_resource_limit(request: Request, exc: SqlResourceError) -> JSONResponse:
    return _error(422, "sql_resource_limit", str(exc))


@app.exception_handler(ValueError)
async def bad_value(request: Request, exc: ValueError) -> Any:
    # A pydantic error here means we built a bad response: a server fault, not a bad filter.
    if isinstance(exc, ValidationError):
        raise exc
    return _error(400, "bad_filter", str(exc))
