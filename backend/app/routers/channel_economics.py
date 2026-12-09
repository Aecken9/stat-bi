"""Live router for Channel & Campaign Economics (API.md Wave 6 pin 1e; L-VIZ)."""

from __future__ import annotations

import calendar
import datetime as dt
from typing import Any

import numpy as np
from fastapi import APIRouter

from app.routers.common import Db, date_range, open_queries
from app.schemas import ChannelEconomicsRequest, ChannelEconomicsResponse
from app.services import bi_queries
from app.services.blindspots import range_name
from app.services.comparison import resolve_comparison_window
from app.services.viz_economics import (
    build_channel_economics,
    economics_period_verdict,
    group_orders_frame,
)

router = APIRouter()


def _cuts_a_month(start: dt.date, end: dt.date) -> bool:
    """True when ``[start, end]`` begins mid-month or ends before a month's last day."""
    return start.day != 1 or end.day != calendar.monthrange(end.year, end.month)[1]


@router.post(
    "/api/dashboard/channel-economics",
    response_model=ChannelEconomicsResponse,
    response_model_exclude_unset=True,
)
def channel_economics(body: ChannelEconomicsRequest, db: Db) -> Any:
    queries = open_queries(db, body)
    level = body.level or "channel"
    spend_hidden = bool(body.filters.regions or body.filters.devices or body.filters.tiers)
    statistical = body.lens == "statistical"

    start, end = date_range(queries, body.filters)
    summary_fn = (
        bi_queries.get_channel_economics_summary
        if level == "channel"
        else bi_queries.get_campaign_economics_summary
    )
    key_col = "channel" if level == "channel" else "campaign_id"

    comparing = body.comparison_mode is not None or body.comparison_window is not None
    verdict: dict[str, Any] | None = None

    if comparing:
        resolved = resolve_comparison_window(
            body.comparison_mode,
            body.comparison_window,
            start,
            end,
            default_mode="mom",
        )
        comparison_window_label: str | None = resolved.label
        spend_prorated = _cuts_a_month(resolved.current_from, resolved.current_to) or _cuts_a_month(
            resolved.previous_from, resolved.previous_to
        )
        active_filters = body.filters.model_copy(
            update={"date_from": resolved.current_from, "date_to": resolved.current_to}
        )
        prev_filters = body.filters.model_copy(
            update={"date_from": resolved.previous_from, "date_to": resolved.previous_to}
        )
    else:
        comparison_window_label = None if start > end else f"{range_name(start, end)} · whole range"
        spend_prorated = start <= end and _cuts_a_month(start, end)
        active_filters = body.filters
        prev_filters = None

    summary_frame = queries.run(summary_fn, active_filters)
    summary_records = summary_frame.to_dict("records")

    if statistical:
        orders_frame = queries.run(bi_queries.get_economics_orders, active_filters, level=level)
        orders_by_key = group_orders_frame(orders_frame, key_col)
    else:
        orders_frame = None
        orders_by_key = {}

    rows, overall, spend_note = build_channel_economics(
        summary_records,
        orders_by_key,
        level=level,
        spend_hidden=spend_hidden,
        statistical=statistical,
        spend_prorated=spend_prorated,
    )

    if comparing and statistical and prev_filters is not None:
        prev_summary = queries.run(summary_fn, prev_filters)
        prev_orders = queries.run(bi_queries.get_economics_orders, prev_filters, level=level)
        prev_sessions = int(prev_summary["sessions"].sum()) if not prev_summary.empty else 0
        prev_spend = (
            None
            if spend_hidden
            else (float(prev_summary["spend"].sum()) if not prev_summary.empty else 0.0)
        )
        prev_margins = (
            prev_orders["net_margin"].to_numpy(dtype=float)
            if not prev_orders.empty
            else np.empty(0, dtype=float)
        )
        curr_margins = (
            orders_frame["net_margin"].to_numpy(dtype=float)
            if orders_frame is not None and not orders_frame.empty
            else np.empty(0, dtype=float)
        )
        verdict = economics_period_verdict(
            prev_sessions=prev_sessions,
            prev_spend=prev_spend,
            prev_margins=prev_margins,
            curr_sessions=int(overall["sessions"]),
            curr_spend=overall["spend"],
            curr_margins=curr_margins,
            spend_hidden=spend_hidden,
        )

    return {
        "level": level,
        "comparison_window": comparison_window_label,
        "rows": rows,
        "overall": overall,
        "spend_note": spend_note,
        "verdict": verdict,
        "evidence_level": "descriptive",
        "sql": queries.sql,
    }
