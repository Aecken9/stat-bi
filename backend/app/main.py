"""Wave 0 stub of the StatLens BI API.

Every route in docs/contracts/API.md is registered with its real request and response models and
answers with the matching fixture from `frontend/src/mocks/`, so `/openapi.json` is complete before
any engine exists. L-API replaces the fixture responses with service calls.
"""

import json
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request, UploadFile
from fastapi.exception_handlers import http_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from starlette.exceptions import HTTPException

from app.schemas import (
    BlindspotsRequest,
    BlindspotsResponse,
    ChartId,
    ChartRequest,
    ChartResponse,
    Dataset,
    DatasetUploadResponse,
    DistributionRequest,
    DistributionResponse,
    ErrorCode,
    ErrorDetail,
    ErrorResponse,
    FilterOptionsResponse,
    HealthResponse,
    HypothesisRequest,
    HypothesisResponse,
    KpisRequest,
    KpisResponse,
    RegressionRequest,
    RegressionResponse,
    TimeseriesRequest,
    TimeseriesResponse,
)

MOCKS_DIR = Path(__file__).resolve().parents[2] / "frontend" / "src" / "mocks"
UPLOAD_PATH = "/api/datasets/upload"

app = FastAPI(
    title="StatLens BI API",
    version="0.1.0",
    # One `Filters` type in the generated TypeScript, not `Filters-Input` / `Filters-Output`.
    separate_input_output_schemas=False,
    responses={
        "4XX": {"model": ErrorResponse, "description": "Client error"},
        "5XX": {"model": ErrorResponse, "description": "Server error"},
    },
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173"],
    allow_methods=["*"],
    allow_headers=["*"],
)


def _error(status: int, code: ErrorCode, message: str) -> JSONResponse:
    body = ErrorResponse(error=ErrorDetail(code=code, message=message))
    return JSONResponse(status_code=status, content=body.model_dump())


@app.exception_handler(RequestValidationError)
async def request_validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
    code: ErrorCode = "upload_invalid" if request.url.path == UPLOAD_PATH else "bad_filter"
    message = "; ".join(
        f"{'.'.join(str(part) for part in error['loc'])}: {error['msg']}" for error in exc.errors()
    )
    return _error(422, code, message)


@app.exception_handler(HTTPException)
async def http_error(request: Request, exc: HTTPException) -> Response:
    # A multipart body that can't be parsed fails before validation, as a bare 400.
    if request.url.path == UPLOAD_PATH and exc.status_code == 400:
        return _error(400, "upload_invalid", str(exc.detail))
    return await http_exception_handler(request, exc)


def _fixture(name: str) -> Any:
    return json.loads((MOCKS_DIR / f"{name}.json").read_text(encoding="utf-8"))


def _route_options(model: Any) -> dict[str, Any]:
    # exclude_unset: optional fields a fixture omits stay absent instead of arriving as null.
    return {"response_model": model, "response_model_exclude_unset": True}


@app.get("/api/health", **_route_options(HealthResponse))
def health() -> Any:
    return _fixture("health")


@app.get("/api/datasets", **_route_options(list[Dataset]))
def list_datasets() -> Any:
    return _fixture("datasets")


@app.post(UPLOAD_PATH, **_route_options(DatasetUploadResponse))
def upload_dataset(file: UploadFile) -> Any:
    return _fixture("datasets-upload")


@app.get("/api/dashboard/filter-options", **_route_options(FilterOptionsResponse))
def filter_options(dataset: str) -> Any:
    return _fixture("dashboard-filter-options")


@app.post("/api/dashboard/kpis", **_route_options(KpisResponse))
def kpis(body: KpisRequest) -> Any:
    return _fixture("dashboard-kpis")


@app.post("/api/dashboard/chart/{chart_id}", **_route_options(ChartResponse))
def chart(chart_id: ChartId, body: ChartRequest) -> Any:
    return _fixture(f"dashboard-chart-{chart_id}")


@app.post("/api/dashboard/blindspots", **_route_options(BlindspotsResponse))
def blindspots(body: BlindspotsRequest) -> Any:
    return _fixture("dashboard-blindspots")


@app.post("/api/statlab/hypothesis", **_route_options(HypothesisResponse))
def statlab_hypothesis(body: HypothesisRequest) -> Any:
    return _fixture("statlab-hypothesis")


@app.post("/api/statlab/regression", **_route_options(RegressionResponse))
def statlab_regression(body: RegressionRequest) -> Any:
    return _fixture("statlab-regression")


@app.post("/api/statlab/timeseries", **_route_options(TimeseriesResponse))
def statlab_timeseries(body: TimeseriesRequest) -> Any:
    return _fixture("statlab-timeseries")


@app.post("/api/statlab/distribution", **_route_options(DistributionResponse))
def statlab_distribution(body: DistributionRequest) -> Any:
    return _fixture("statlab-distribution")
