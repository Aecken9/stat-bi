"""The dashboard routes: filter options, KPIs, charts and the blindspot audit."""

from typing import Any

import pandas as pd
from fastapi import APIRouter

from app.routers.charts import CHARTS
from app.routers.common import (
    Db,
    Queries,
    date_range,
    iso,
    latency_history,
    open_queries,
)
from app.routers.kpis import kpis_response
from app.schemas import (
    BlindspotsRequest,
    BlindspotsResponse,
    ChartId,
    ChartRequest,
    ChartResponse,
    FilterOptionsResponse,
    Filters,
    KpisRequest,
    KpisResponse,
)
from app.services import bi_queries
from app.services.blindspots import detect_blindspots, last_two_months, last_two_quarters

router = APIRouter()


def _route_options(model: Any) -> dict[str, Any]:
    # exclude_unset: optional fields a response omits stay absent instead of arriving as null.
    return {"response_model": model, "response_model_exclude_unset": True}


def audit(queries: Queries, filters: Filters) -> list[dict[str, Any]]:
    """Fetch what the rules read, under the request's filters, and run them."""
    start, end = date_range(queries, filters)
    months, quarters = last_two_months(start, end), last_two_quarters(start, end)
    funnel, order_values = pd.DataFrame(), pd.DataFrame()
    if quarters is not None:
        labels = [q.label for q in quarters]
        funnel = queries.run(bi_queries.get_channel_funnel, filters, periods=labels)
        order_values = queries.run(bi_queries.get_order_values, filters, periods=labels)
    monthly = queries.run(bi_queries.get_monthly_kpis, filters)
    campaigns = queries.run(bi_queries.get_campaigns, filters)
    promo_orders = queries.run(
        bi_queries.get_regression_frame,
        filters,
        outcome="net_margin",
        predictors=["promo"],
        controls=["tenure_days", "tier"],
        family="ols",
    )
    latency, latency_span, latency_since = latency_history(queries, filters)
    return detect_blindspots(
        monthly=monthly,
        months=months,
        funnel=funnel,
        order_values=order_values,
        quarters=quarters,
        campaigns=campaigns,
        promo_orders=promo_orders,
        latency=latency,
        latency_span=latency_span,
        latency_since=latency_since,
        filters=filters.model_dump(mode="json", exclude_none=True),
    )


@router.get("/api/dashboard/filter-options", **_route_options(FilterOptionsResponse))
def filter_options(dataset: str, db: Db) -> Any:
    row = Queries(db.open(dataset)).run(bi_queries.get_filter_options).iloc[0]
    options = {key: list(row[key]) for key in ("channels", "regions", "devices", "tiers")}
    return options | {"date_min": iso(row["date_min"]), "date_max": iso(row["date_max"])}


@router.post("/api/dashboard/kpis", **_route_options(KpisResponse))
def kpis(body: KpisRequest, db: Db) -> Any:
    queries = open_queries(db, body)
    return kpis_response(queries, body) | {"sql": queries.sql}


@router.post("/api/dashboard/chart/{chart_id}", **_route_options(ChartResponse))
def chart(chart_id: ChartId, body: ChartRequest, db: Db) -> Any:
    queries = open_queries(db, body)
    data, overlay, *card = CHARTS[chart_id](queries, body.filters, body.lens, body.options)
    response = {"chart_id": chart_id, "data": data, "sql": queries.sql}
    if overlay is not None:
        response["lens_overlay"] = overlay
    for fields in card:  # Wave 5 pin 5: comparison_window, verdict, evidence_level
        response |= {key: value for key, value in fields.items() if value is not None}
    return response


@router.post("/api/dashboard/blindspots", **_route_options(BlindspotsResponse))
def blindspots(body: BlindspotsRequest, db: Db) -> Any:
    queries = open_queries(db, body)
    return {"blindspots": audit(queries, body.filters), "sql": queries.sql}
