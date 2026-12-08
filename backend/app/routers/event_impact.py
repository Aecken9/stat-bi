"""Stub router for Event Impact / DiD studio (API.md Wave 6 pin 3; filled in by L-DID)."""

import json
from typing import Any

from fastapi import APIRouter

from app.routers.datasets import MOCKS_DIR
from app.schemas import EventImpactRequest, EventImpactResponse

router = APIRouter()


def _load_mock(name: str) -> Any:
    return json.loads((MOCKS_DIR / f"{name}.json").read_text(encoding="utf-8"))


@router.post(
    "/api/statlab/event-impact",
    response_model=EventImpactResponse,
    response_model_exclude_unset=True,
)
def event_impact(body: EventImpactRequest) -> Any:
    if body.treated == body.control:
        raise ValueError("treated and control segments must be different")
    # Stub until L-DID implements difference-in-differences with week-clustered SEs.
    return _load_mock("statlab-event-impact")
