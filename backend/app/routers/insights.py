"""Stub router for the Wave 6 insight engine (API.md Wave 6 pin 2; filled in by L-INSIGHTS)."""

import json
from typing import Any

from fastapi import APIRouter

from app.routers.datasets import MOCKS_DIR
from app.schemas import (
    ExploreRequest,
    ExploreResponse,
    RootCauseRequest,
    RootCauseResponse,
    SessionBudgetRequest,
    SessionBudgetResponse,
    WhatChangedRequest,
    WhatChangedResponse,
)

router = APIRouter()


def _load_mock(name: str) -> Any:
    return json.loads((MOCKS_DIR / f"{name}.json").read_text(encoding="utf-8"))


def _route_options(model: Any) -> dict[str, Any]:
    return {"response_model": model, "response_model_exclude_unset": True}


@router.post("/api/insights/explore", **_route_options(ExploreResponse))
def explore(body: ExploreRequest) -> Any:
    # Stub until L-INSIGHTS implements the multi-family BH-FDR dataset scan.
    _ = body
    return _load_mock("insights-explore")


@router.post("/api/insights/what-changed", **_route_options(WhatChangedResponse))
def what_changed(body: WhatChangedRequest) -> Any:
    # Stub until L-INSIGHTS implements the ranked What-changed brief.
    _ = body
    return _load_mock("insights-what-changed")


@router.post("/api/insights/root-cause", **_route_options(RootCauseResponse))
def root_cause(body: RootCauseRequest) -> Any:
    # Stub until L-INSIGHTS implements multi-dimension rate-and-mix root cause.
    _ = body
    return _load_mock("insights-root-cause")


@router.post("/api/insights/session-budget", **_route_options(SessionBudgetResponse))
def session_budget(body: SessionBudgetRequest) -> Any:
    # Stub until L-INSIGHTS implements live session BH-FDR adjustment & SQL audit trail.
    _ = body
    return _load_mock("insights-session-budget")
