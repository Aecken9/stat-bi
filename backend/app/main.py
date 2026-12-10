"""StatLens BI API: the FastAPI app, CORS and the contract's error shape.

The routes live in `app.routers`; they answer from NovaCart (`services.bi_queries`) and from
uploaded CSVs (`services.upload_queries`) through the statistical engines.
"""

import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exception_handlers import http_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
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
from app.services.sql_worker import demo_mode

__all__ = ["MOCKS_DIR", "app", "serve_frontend"]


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


def serve_frontend(api: FastAPI, static_dir: Path) -> None:
    """Serve the built UI from `static_dir`, with `index.html` for any path that is not a file.

    Call it after the API routers are included, so they keep priority; an unknown `/api` path
    stays a 404 and never turns into the UI.
    """
    root = static_dir.resolve()
    index = root / "index.html"
    if not index.is_file():
        raise RuntimeError(f"STATIC_DIR holds no index.html: {root}")

    def ui(path: str) -> Response:
        if path == "api" or path.startswith("api/"):
            raise HTTPException(404)
        try:
            file = (root / path).resolve()
            found = file.is_relative_to(root) and file.is_file()
        except (OSError, ValueError):  # a name too long, or with a NUL byte
            found = False
        hashed = path.startswith("assets/")  # Vite puts a content hash in these names
        if found and file != index:
            cache = "public, max-age=31536000, immutable" if hashed else "no-cache"
            return FileResponse(file, headers={"Cache-Control": cache})
        if hashed:  # a bundle from an older build must not come back as HTML
            raise HTTPException(404)
        return FileResponse(index, headers={"Cache-Control": "no-cache"})

    api.add_api_route("/{path:path}", ui, methods=["GET", "HEAD"], include_in_schema=False)


# Set in the Docker image, where one process serves the API and the built UI on one origin.
if static_dir := os.environ.get("STATIC_DIR"):
    serve_frontend(app, Path(static_dir))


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
    message = str(exc)
    if demo_mode() and "upload_" in message:
        message += " The public demo keeps only recent uploads; upload the file again."
    return _error(404, "dataset_not_found", message)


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
