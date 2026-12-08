"""Stub router for channel economics (API.md Wave 6 pin 1e; filled in by L-VIZ)."""

import json
from typing import Any

from fastapi import APIRouter

from app.routers.datasets import MOCKS_DIR
from app.schemas import ChannelEconomicsRequest, ChannelEconomicsResponse

router = APIRouter()


def _load_mock(name: str) -> Any:
    return json.loads((MOCKS_DIR / f"{name}.json").read_text(encoding="utf-8"))


@router.post(
    "/api/dashboard/channel-economics",
    response_model=ChannelEconomicsResponse,
    response_model_exclude_unset=True,
)
def channel_economics(body: ChannelEconomicsRequest) -> Any:
    # Stub until L-VIZ implements live channel/campaign economics with bootstrap CIs.
    _ = body
    return _load_mock("dashboard-channel-economics")
