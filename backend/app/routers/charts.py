"""The dashboard charts. Each builder returns `(data, lens_overlay or None)`, or
`(data, lens_overlay or None, card)` where `card` holds the response's card fields
(`comparison_window`, `verdict`, `evidence_level`; API.md Wave 5 pin 5).

The overlay is None in the traditional lens, and when a cohort is too small to compute it: the
data stays (API.md pin 5). `options` is the request's `ChartOptions` (Wave 5 pins 3 and 8).
"""

from typing import Any

import numpy as np
import pandas as pd

from app.routers.bridge import revenue_bridge
from app.routers.common import (
    LATENCY_METRIC,
    Queries,
    date_range,
    iso,
    latency_history,
)
from app.schemas import ChartOptions, Filters, Lens
from app.services import InsufficientDataError, bi_queries
from app.services.blindspots import (
    ChannelQuarter,
    Period,
    campaign_shrinkage,
    channel_decomposition,
    last_two_quarters,
    latency_shifts,
    mean_excluding_top,
    promo_models,
)
from app.services.distributions import describe
from app.services.hypothesis import wilson_ci

Card = dict[str, Any]
Chart = (
    tuple[dict[str, Any], dict[str, Any] | None]
    | tuple[dict[str, Any], dict[str, Any] | None, Card]
)
MIN_LENS_ORDERS = 3  # skewness needs three values


def trend(
    queries: Queries, filters: Filters, lens: Lens, options: ChartOptions | None = None
) -> Chart:
    monthly = queries.run(bi_queries.get_monthly_kpis, filters)
    points = [
        {
            "period": str(r.period),
            "sessions": int(r.sessions),
            "orders": int(r.orders),
            "conversion_pct": float(r.conversion_pct),
            "revenue": float(r.revenue),
            "aov": float(r.aov),
        }
        for r in monthly.itertuples()
    ]
    data = {"granularity": "month", "points": points}
    if lens == "traditional":
        return data, None
    intervals = [(p["period"], wilson_ci(p["orders"], p["sessions"])) for p in points]
    latency, span, since = latency_history(queries, filters)
    shifts = latency_shifts(latency, span, since)
    overlay = {
        "conversion_ci": [
            {"period": period, "ci_low": ci.ci_low_pct, "ci_high": ci.ci_high_pct}
            for period, ci in intervals
        ],
        "changepoints": [
            {
                "metric": LATENCY_METRIC,
                "device": s.device,
                "date": s.date.isoformat(),
                "magnitude": s.magnitude,
                "p_value": s.p_value,
            }
            for s in shifts
        ],
    }
    return data, overlay


def _quarters(queries: Queries, filters: Filters) -> tuple[Period, Period]:
    quarters = last_two_quarters(*date_range(queries, filters))
    if quarters is None:
        raise InsufficientDataError("the date range needs at least two full calendar quarters")
    return quarters


def _funnel_cell(cell: ChannelQuarter) -> dict[str, Any]:
    return {
        "sessions": cell.sessions,
        "orders": cell.orders,
        "conversion_pct": cell.conversion_pct,
        "spend": cell.spend,
    }


def channel(
    queries: Queries, filters: Filters, lens: Lens, options: ChartOptions | None = None
) -> Chart:
    quarters = _quarters(queries, filters)
    labels = [q.label for q in quarters]
    funnel = queries.run(bi_queries.get_channel_funnel, filters, periods=labels)
    split = channel_decomposition(funnel, quarters)
    data = {
        "periods": labels,
        "rows": [
            {"channel": name, "q2": _funnel_cell(a), "q3": _funnel_cell(b)}
            for name, (a, b) in zip(split.channels, split.cells, strict=True)
        ],
        "overall": {"q2": _funnel_cell(split.overall[0]), "q3": _funnel_cell(split.overall[1])},
    }
    if lens == "traditional":
        return data, None
    result = split.kitagawa
    overlay = {
        "simpson_detected": result.simpson_detected,
        "kitagawa": {
            "total_change_pp": result.total_change_pp,
            "rate_effect_pp": result.rate_effect_pp,
            "mix_effect_pp": result.mix_effect_pp,
        },
        "channels": [
            {
                "channel": segment.segment,
                "q2_share_pct": segment.share_a_pct,
                "q3_share_pct": segment.share_b_pct,
                "q2_ci_pct": [a.ci_low_pct, a.ci_high_pct],
                "q3_ci_pct": [b.ci_low_pct, b.ci_high_pct],
                "rate_effect_pp": segment.rate_effect_pp,
                "mix_effect_pp": segment.mix_effect_pp,
            }
            for segment, (a, b) in zip(result.segments, split.cells, strict=True)
        ],
    }
    return data, overlay


def campaigns(
    queries: Queries, filters: Filters, lens: Lens, options: ChartOptions | None = None
) -> Chart:
    frame = queries.run(bi_queries.get_campaigns, filters)
    # Spend can only be attributed by date and channel, so a ratio would mislead otherwise.
    spend_matches = not (filters.regions or filters.devices or filters.tiers)
    data = {
        "rows": [
            {
                "campaign_id": int(r.campaign_id),
                "campaign_name": str(r.campaign_name),
                "channel": str(r.channel),
                "start_date": iso(r.start_date),
                "end_date": iso(r.end_date),
                "sessions": int(r.sessions),
                "orders": int(r.orders),
                "conversion_pct": float(r.conversion_pct),
                "spend": float(r.spend),
                "revenue": float(r.revenue),
                "roi": float(r.roi) if spend_matches else None,
            }
            for r in frame.itertuples()
        ]
    }
    if lens == "traditional" or len(frame) < 2:  # nothing to shrink toward
        return data, None
    result = campaign_shrinkage(frame)
    overlay = {
        "pooled_rate_pct": result.pooled_rate_pct,
        "prior": {"alpha": result.prior_alpha, "beta": result.prior_beta},
        "fdr_q": result.fdr_q,
        "n_significant": result.n_significant,
        "rows": [
            {
                "campaign_id": int(row.label),
                "ci_low": row.ci_low_pct,
                "ci_high": row.ci_high_pct,
                "shrunk_pct": row.shrunk_pct,
                "raw_rank": row.raw_rank,
                "shrunk_rank": row.shrunk_rank,
                "p_value": row.p_value,
                "q_value": row.q_value,
                "significant": row.significant,
            }
            for row in result.rows
        ],
        "funnel": funnel_limits(result.funnel),
    }
    return data, overlay


def funnel_limits(funnel: Any) -> dict[str, Any]:
    return {
        "n": funnel.n,
        "lo95_pct": funnel.lo95_pct,
        "hi95_pct": funnel.hi95_pct,
        "lo998_pct": funnel.lo998_pct,
        "hi998_pct": funnel.hi998_pct,
    }


def _distribution(label: str, orders: pd.DataFrame) -> dict[str, Any]:
    values = orders.loc[orders["period"] == label, "gross_revenue"].to_numpy(dtype=float)
    return {
        "period": label,
        "skew": describe(values).summary.skew,
        "mean_excl_top1pct": mean_excluding_top(values),
        "values": values.tolist(),
    }


def aov(
    queries: Queries, filters: Filters, lens: Lens, options: ChartOptions | None = None
) -> Chart:
    labels = [q.label for q in _quarters(queries, filters)]
    summary = queries.run(bi_queries.get_aov_quarters, filters, periods=labels)
    if len(summary) < len(labels):
        raise InsufficientDataError(f"no orders match in both {labels[0]} and {labels[1]}")
    promo = queries.run(bi_queries.get_promo_summary, filters)
    data = {
        "quarters": [
            {
                "period": str(r.period),
                "orders": int(r.orders),
                "revenue": float(r.revenue),
                "mean_order_value": float(r.mean_order_value),
                "median_order_value": float(r.median_order_value),
            }
            for r in summary.itertuples()
        ],
        "promo": [
            {
                "group": str(r["group"]),
                "customers": int(r["customers"]),
                "orders": int(r["orders"]),
                "mean_ltv": float(r["mean_ltv"]),
                "mean_net_margin": float(r["mean_net_margin"]),
            }
            for r in promo.to_dict("records")
        ],
    }
    if lens == "traditional" or summary["orders"].min() < MIN_LENS_ORDERS:
        return data, None
    orders = queries.run(bi_queries.get_order_values, filters, periods=labels)
    wholesale = orders[(orders["period"] == labels[1]) & orders["is_wholesale"].astype(bool)]
    frame = queries.run(
        bi_queries.get_regression_frame,
        filters,
        outcome="net_margin",
        predictors=["promo"],
        controls=["tenure_days", "tier"],
        family="ols",
    )
    try:
        models = promo_models(frame)
    except InsufficientDataError:  # no promo comparison in this cohort
        return data, None
    overlay = {
        "distributions": [_distribution(label, orders) for label in labels],
        "wholesale_values": np.sort(wholesale["gross_revenue"].to_numpy(dtype=float))[
            ::-1
        ].tolist(),
        "promo_adjusted": next(c for c in models.adjusted if c.term == "promo").model_dump(),
    }
    return data, overlay


CHARTS = {
    "trend": trend,
    "channel": channel,
    "campaigns": campaigns,
    "aov": aov,
    "revenue_bridge": revenue_bridge,
}
