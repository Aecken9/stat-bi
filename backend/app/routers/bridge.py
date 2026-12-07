"""The revenue bridge card (API.md Wave 5 pin 3; L-KPI): revenue = days × sessions per day ×
conversion × AOV, decomposed on the log scale.

Stub: the pinned shape with nothing computed, until L-KPI fills it in.
"""

from typing import Any

from app.routers.common import Queries
from app.schemas import ChartOptions, Filters, Lens, RevenueBridgeData


def revenue_bridge(
    queries: Queries, filters: Filters, lens: Lens, options: ChartOptions | None = None
) -> tuple[dict[str, Any], dict[str, Any] | None]:
    target = (options.target if options else None) or "revenue"
    data = RevenueBridgeData(
        target=target,
        previous_total=None,
        current_total=None,
        total_usd=None,
        total_pct=None,
        total_log_change=None,
        steps=[],
    )
    return data.model_dump(mode="json"), None
