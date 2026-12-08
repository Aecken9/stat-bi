"""The revenue bridge card (API.md Wave 5 pin 3; L-KPI): revenue = days × sessions per day ×
conversion × AOV (× net margin % for net profit), decomposed on the log scale (LMDI).

Same window as the KPI strip (the last two full months). `data` holds the observed factors and
their exact log split in both lenses; the statistical lens adds day-bootstrap intervals
(`lens_overlay`) and the revenue KPI's per-day verdict. The bridge's AOV is over all orders,
wholesale included, so that the factors multiply back to revenue.
"""

from typing import Any

from app.routers.common import Queries
from app.routers.kpis import daily_flows, kpi_months, month_rows, thresholds_for
from app.schemas import ChartOptions, Filters, Lens, RevenueBridgeData, RevenueBridgeOverlay
from app.services import InsufficientDataError, kpi_queries
from app.services.kpi_stats import (
    MIN_N,
    BridgeInput,
    bridge_data,
    bridge_overlay,
    comparison_window,
    flow_verdict,
)


def revenue_bridge(
    queries: Queries, filters: Filters, lens: Lens, options: ChartOptions | None = None
) -> tuple[dict[str, Any], dict[str, Any] | None, dict[str, Any]]:
    target = (options.target if options else None) or "revenue"
    previous, latest = kpi_months(queries, filters)
    daily = daily_flows(queries, filters, (previous, latest))
    rows = [month_rows(daily, m) for m in (previous, latest)]
    months = [
        BridgeInput(
            r["sessions"].to_numpy(),
            r["orders"].to_numpy(),
            r["revenue"].to_numpy(),
            r["net_margin"].to_numpy(),
        )
        for r in rows
    ]
    payload = bridge_data(months[0], months[1], target)
    orders = queries.run(kpi_queries.get_kpi_orders, filters, previous.start, latest.end)
    wholesale = int(orders["is_wholesale"].astype(bool).sum())
    if wholesale:
        plural = "order" if wholesale == 1 else "orders"
        payload["segment_note"] = (
            f"includes {wholesale} wholesale {plural}, so its AOV differs from the retail AOV tile"
        )
    data = RevenueBridgeData.model_validate(payload).model_dump(mode="json", exclude_none=True)
    card: dict[str, Any] = {
        "comparison_window": comparison_window(previous.start, latest.start),
        "evidence_level": "descriptive",
    }
    if lens != "statistical":
        return data, None, card

    column = "net_margin" if target == "net_profit" else "revenue"
    kpi_id = "net_margin" if target == "net_profit" else "revenue"
    series = [r[column] for r in rows]
    enough = min(m.orders.sum() for m in months) >= MIN_N
    card["verdict"] = flow_verdict(
        series[0].to_numpy(),
        series[1].to_numpy(),
        series[0].index,
        series[1].index,
        thresholds_for(None)[kpi_id],
        enough=enough,
    ).verdict
    if not enough:  # the verdict says too little data, so no intervals either (CCR #7)
        return data, None, card
    try:
        overlay = RevenueBridgeOverlay.model_validate(
            bridge_overlay(months[0], months[1], target)
        ).model_dump(mode="json")
    except InsufficientDataError:  # too many resamples cannot be logged: keep data (CCR #7)
        overlay = None
    return data, overlay, card
