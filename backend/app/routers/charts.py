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
    RevenuePerSession,
    campaign_hierarchy,
    campaign_shrinkage,
    channel_changes,
    channel_decomposition,
    last_two_quarters,
    latency_shifts,
    mean_excluding_top,
    period_name,
    promo_models,
    range_name,
    revenue_per_session,
    tied_ranks,
)
from app.services.comparison import resolve_comparison_window
from app.services.distributions import describe
from app.services.hypothesis import wilson_ci
from app.services.viz_trend import build_expected_range_overlay

Card = dict[str, Any]
TAU_FLOOR = 1e-3  # logit-scale SD; the REML optimizer's lower bound is 1e-4
Chart = (
    tuple[dict[str, Any], dict[str, Any] | None]
    | tuple[dict[str, Any], dict[str, Any] | None, Card]
)
MIN_LENS_ORDERS = 3  # skewness needs three values


def trend(
    queries: Queries, filters: Filters, lens: Lens, options: ChartOptions | None = None
) -> Chart:
    metric = options.metric if options and options.metric is not None else "conversion_pct"
    split_by = options.split_by if options else None

    monthly = queries.run(bi_queries.get_monthly_kpis, filters)
    points = [
        {
            "period": str(r.period),
            "sessions": int(r.sessions),
            "orders": int(r.orders),
            "conversion_pct": float(r.conversion_pct),
            "revenue": float(r.revenue),
            "aov": float(r.aov),
            "net_margin": float(r.net_margin),
        }
        for r in monthly.itertuples()
    ]
    data: dict[str, Any] = {"granularity": "month", "points": points}
    if split_by is not None:
        split_frame = queries.run(bi_queries.get_monthly_kpis_split, filters, split_by=split_by)
        multiples: list[dict[str, Any]] = []
        if not split_frame.empty:
            for group_val, group_df in split_frame.groupby("group_val", sort=True):
                multiples.append(
                    {
                        "group": str(group_val),
                        "points": [
                            {
                                "period": str(r.period),
                                "sessions": int(r.sessions),
                                "orders": int(r.orders),
                                "conversion_pct": float(r.conversion_pct),
                                "revenue": float(r.revenue),
                                "aov": float(r.aov),
                                "net_margin": float(r.net_margin),
                            }
                            for r in group_df.itertuples()
                        ],
                    }
                )
        data["small_multiples"] = multiples

    card: Card = {
        "comparison_window": _trend_window(queries, filters),
        "evidence_level": "descriptive",
    }
    if lens == "traditional":
        return data, None, _present(card)
    intervals = [(p["period"], wilson_ci(p["orders"], p["sessions"])) for p in points]
    latency, span, since = latency_history(queries, filters)
    shifts = latency_shifts(latency, span, since)
    expected_range, expected_range_meta = build_expected_range_overlay(
        points, metric=metric, date_from=filters.date_from, date_to=filters.date_to
    )
    overlay: dict[str, Any] = {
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
                # Another metric's step: shown beside conversion, never as its cause (D11).
                "kind": "related_event",
                "label": f"related event ({s.device} checkout latency)",
            }
            for s in shifts
        ],
        "expected_range": expected_range,
    }
    if expected_range_meta is not None:
        overlay["expected_range_meta"] = expected_range_meta
    return data, overlay, _present(card)


def _present(card: Card) -> Card:
    """The card fields that have a value (API.md Wave 5 pin 11)."""
    return {key: value for key, value in card.items() if value is not None}


def _trend_window(queries: Queries, filters: Filters) -> str | None:
    """ "Dec 2025 – Nov 2026 · monthly" (API.md Wave 5 pin 5); None for an empty range."""
    start, end = date_range(queries, filters)
    return None if start > end else f"{range_name(start, end)} · monthly"


def _quarters(queries: Queries, filters: Filters) -> tuple[Period, Period]:
    quarters = last_two_quarters(*date_range(queries, filters))
    if quarters is None:
        raise InsufficientDataError("the date range needs at least two full calendar quarters")
    return quarters


def _chart_periods(
    queries: Queries, filters: Filters, options: ChartOptions | None
) -> tuple[tuple[Period, Period], str, bool]:
    """Return ``((previous, current), window_label, is_custom_or_mom)`` for Channel / AOV."""
    mode = options.comparison_mode if options else None
    window = options.comparison_window if options else None
    if mode is None and window is None:
        quarters = _quarters(queries, filters)
        return quarters, f"{period_name(quarters[1])} vs {period_name(quarters[0])}", False
    resolved = resolve_comparison_window(
        mode, window, *date_range(queries, filters), default_mode="qoq"
    )
    curr_label, prev_label = resolved.label.split(" vs ", 1)
    periods = (
        Period(prev_label, resolved.previous_from, resolved.previous_to),
        Period(curr_label, resolved.current_from, resolved.current_to),
    )
    return periods, resolved.label, resolved.mode != "qoq"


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
    quarters, window_label, use_windows = _chart_periods(queries, filters, options)
    labels = [q.label for q in quarters]
    if use_windows:
        funnel = queries.run(
            bi_queries.get_channel_funnel_windows,
            filters,
            quarters[0].start,
            quarters[0].end,
            quarters[1].start,
            quarters[1].end,
            labels[0],
            labels[1],
        )
    else:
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
    card: Card = {
        "comparison_window": window_label,
        "evidence_level": "descriptive",
    }
    if lens == "traditional":
        return data, None, card
    result = split.kitagawa
    stats = channel_changes(split)
    breakdown = stats.breakdown
    overlay = {
        "simpson_detected": result.simpson_detected,
        "kitagawa": {
            "total_change_pp": result.total_change_pp,
            "rate_effect_pp": result.rate_effect_pp,
            "mix_effect_pp": result.mix_effect_pp,
            # Bootstrap intervals (sessions resampled within each quarter), D9.
            "total_change_ci_pp": [breakdown.change_ci_low_pp, breakdown.change_ci_high_pp],
            "rate_effect_ci_pp": [breakdown.rate_ci_low_pp, breakdown.rate_ci_high_pp],
            "mix_effect_ci_pp": [breakdown.mix_ci_low_pp, breakdown.mix_ci_high_pp],
            "q2_rate_pct": breakdown.rate_a_pct,
            "q3_rate_pct": breakdown.rate_b_pct,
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
                **_channel_change(change),
            }
            for segment, (a, b), change in zip(
                result.segments, split.cells, stats.changes, strict=True
            )
        ],
        "channels_up": stats.channels_up,
        "channels_down": sum(1 for c in stats.changes if c is not None and c.diff_pp < 0),
        "sign_test_p": None if stats.sign is None else stats.sign.p_value,
        "cmh_p": None if stats.cmh is None else stats.cmh.p_value,
        "cmh_odds_ratio": None if stats.cmh is None else _finite(stats.cmh.odds_ratio),
        "resamples": breakdown.n_boot,
    }
    card["verdict"] = stats.verdict()
    return data, overlay, card


def _channel_change(change: Any) -> dict[str, Any]:
    """A channel's later minus earlier rate and its Newcombe interval; nothing without sessions."""
    if change is None:
        return {}
    return {"change_pp": change.diff_pp, "change_ci_pp": [change.ci_low_pp, change.ci_high_pp]}


def _finite(value: float) -> float | None:
    return value if np.isfinite(value) else None


def campaigns(
    queries: Queries, filters: Filters, lens: Lens, options: ChartOptions | None = None
) -> Chart:
    # A campaign that spent in the window without a session stays on the leaderboard.
    frame = queries.run(bi_queries.get_campaigns, filters, include_idle=True)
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
                "conversion_pct": None if r.sessions == 0 else float(r.conversion_pct),
                "spend": float(r.spend),
                "revenue": float(r.revenue),
                "roi": float(r.roi) if spend_matches else None,
            }
            for r in frame.itertuples()
        ]
    }
    start, end = date_range(queries, filters)
    card: Card = {
        "comparison_window": None if start > end else f"{range_name(start, end)} · whole range",
        "evidence_level": "descriptive",
    }
    frame = frame[frame["sessions"] > 0].reset_index(drop=True)  # statistics need trials
    if lens == "traditional" or len(frame) < 2:  # nothing to shrink toward
        return data, None, _present(card)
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
    _add_hierarchy(overlay, frame, queries, filters)
    return data, overlay, _present(card)


def _add_hierarchy(
    overlay: dict[str, Any], frame: pd.DataFrame, queries: Queries, filters: Filters
) -> None:
    """Pin 10's within-channel adjusted rates, credible and rank intervals and revenue per
    session, merged into the overlay rows (same order as the frame). Left out, with the global
    shrinkage kept, when there are too few campaigns for the hierarchy."""
    try:
        tree = campaign_hierarchy(frame)
    except InsufficientDataError:
        return
    revenue = _revenue_per_session(frame, tree, queries, filters)
    raw = (frame["revenue"] / frame["sessions"]).tolist()
    tau_ci = (tree.tau_ci_low_pp, tree.tau_ci_high_pp)
    # A fit at the optimizer's lower bound is a variance of zero, not a tiny positive one.
    tau_at_zero = tree.tau < TAU_FLOOR
    adjusted_ranks = tied_ranks([unit.adjusted_pct for unit in tree.units])
    overlay["hierarchy"] = {
        "level": "channel",
        "method": "Campaigns shrunk toward their channel, channels toward the overall rate "
        "(two-level normal model on the empirical logit; REML, with the spread between "
        "campaigns penalized so it is not estimated as zero)",
        "tau_pp": 0.0 if tau_at_zero else tree.tau_pp,
        "tau_at_zero": tau_at_zero,
        "tau_ci_pp": None if None in tau_ci else list(tau_ci),
        # A single channel says nothing about the spread between channels.
        "omega_pp": None
        if len(tree.groups) < 2
        else 100 * tree.omega * (tree.overall_pct / 100) * (1 - tree.overall_pct / 100),
        "overall_pct": tree.overall_pct,
        "channels": [
            {
                "channel": group.label,
                "campaigns": group.n_units,
                "adjusted_pct": group.adjusted_pct,
                "cred_low_pct": group.ci_low_pct,
                "cred_high_pct": group.ci_high_pct,
            }
            for group in tree.groups
        ],
        "draws": tree.n_draws,
    }
    if revenue is not None:
        overlay["hierarchy"]["revenue_per_session"] = {
            "method": revenue.method,
            "aov_tau_usd": revenue.aov_tau_usd,
            "order_sd_usd": revenue.order_sd_usd,
            "min_sessions": revenue.min_sessions,
            "draws": revenue.draws,
        }
    for i, (row, unit, usd, adjusted_rank) in enumerate(
        zip(overlay["rows"], tree.units, raw, adjusted_ranks, strict=True)
    ):
        row |= {
            "adjusted_pct": unit.adjusted_pct,
            "cred_low_pct": unit.ci_low_pct,
            "cred_high_pct": unit.ci_high_pct,
            "adjusted_rank": adjusted_rank,  # equal adjusted rates share the better rank
            "rank_low": unit.rank_low,
            "rank_high": unit.rank_high,
            "revenue_per_session": usd,  # raw (pin 10)
        }
        if revenue is not None:
            row |= {
                "revenue_per_session_adjusted": revenue.adjusted[i],
                "revenue_per_session_cred_low": revenue.cred_low[i],
                "revenue_per_session_cred_high": revenue.cred_high[i],
            }
            if revenue.rank[i] is not None:  # absent: too few sessions to rank (pin 5)
                row |= {
                    "revenue_per_session_rank": revenue.rank[i],
                    "revenue_rank_low": revenue.rank_low[i],
                    "revenue_rank_high": revenue.rank_high[i],
                }


def _revenue_per_session(
    frame: pd.DataFrame, tree: Any, queries: Queries, filters: Filters
) -> RevenuePerSession | None:
    """Small-sample adjusted revenue per session; None without two orders to measure the
    spread of order values. The spread is that of retail orders: wholesale orders are a few
    very large ones, never attributed to a campaign (all orders when fewer than two are retail).
    """
    orders = queries.run(bi_queries.get_order_values, filters, periods=None)
    retail = orders.loc[~orders["is_wholesale"].eq(True), "gross_revenue"]  # NULL = retail
    values = retail if retail.count() >= 2 else orders["gross_revenue"]
    if values.count() < 2:
        return None
    try:
        return revenue_per_session(frame, tree, float(values.std(ddof=1)))
    except InsufficientDataError:
        return None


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
    desc = describe(values)
    return {
        "period": label,
        "skew": desc.summary.skew,
        "tail_dominated": desc.tail_dominated,
        "mean_excl_top1pct": mean_excluding_top(values),
        "values": values.tolist(),
    }


def _aov_quarters_segment(
    conn: Any, filters: Filters, *, periods: list[str], segment: str
) -> bi_queries.QueryResult:
    placeholders = ", ".join("?" for _ in periods)
    where_sql, params = bi_queries.build_filter_clause(
        filters,
        extra_conditions=[
            "order_id IS NOT NULL",
            f"quarter IN ({placeholders})",
            "is_wholesale = ?",
        ],
        extra_params=[*periods, segment == "wholesale"],
    )
    sql = (
        "SELECT\n"
        "    quarter AS period,\n"
        "    CAST(COUNT(order_id) AS BIGINT) AS orders,\n"
        "    COALESCE(SUM(CAST(gross_revenue AS DOUBLE)), 0.0) AS revenue,\n"
        "    AVG(CAST(gross_revenue AS DOUBLE)) AS mean_order_value,\n"
        "    MEDIAN(CAST(gross_revenue AS DOUBLE)) AS median_order_value\n"
        "FROM vw_sessions\n"
        f"{where_sql}\n"
        "GROUP BY quarter\n"
        "ORDER BY quarter"
    )
    return bi_queries.QueryResult(
        frame=conn.execute(sql, params).df(),
        trace=[{"label": f"Quarterly AOV summary ({segment})", "sql": sql, "params": params}],
    )


def _order_values_segment(
    conn: Any, filters: Filters, *, periods: list[str], segment: str
) -> bi_queries.QueryResult:
    placeholders = ", ".join("?" for _ in periods)
    where_sql, params = bi_queries.build_filter_clause(
        filters,
        extra_conditions=[
            "order_id IS NOT NULL",
            f"quarter IN ({placeholders})",
            "is_wholesale = ?",
        ],
        extra_params=[*periods, segment == "wholesale"],
    )
    sql = (
        "SELECT\n"
        "    order_id,\n"
        "    quarter AS period,\n"
        "    strftime(month, '%Y-%m') AS month,\n"
        "    date,\n"
        "    CAST(gross_revenue AS DOUBLE) AS gross_revenue,\n"
        "    CAST(net_margin AS DOUBLE) AS net_margin,\n"
        "    is_wholesale,\n"
        "    promo_code,\n"
        "    COALESCE(promo_code = 'SAVE20', FALSE) AS promo\n"
        "FROM vw_sessions\n"
        f"{where_sql}\n"
        "ORDER BY quarter, order_id"
    )
    return bi_queries.QueryResult(
        frame=conn.execute(sql, params).df(),
        trace=[{"label": f"Order values by quarter ({segment})", "sql": sql, "params": params}],
    )


def _promo_summary_segment(conn: Any, filters: Filters, *, segment: str) -> bi_queries.QueryResult:
    where_sql, params = bi_queries.build_filter_clause(
        filters,
        extra_conditions=["order_id IS NOT NULL", "is_wholesale = ?"],
        extra_params=[segment == "wholesale"],
    )
    sql = (
        "WITH filtered_orders AS (\n"
        "    SELECT\n"
        "        order_id,\n"
        "        customer_id,\n"
        "        CAST(gross_revenue AS DOUBLE) AS gross_revenue,\n"
        "        CAST(net_margin AS DOUBLE) AS net_margin,\n"
        "        COALESCE(promo_code = 'SAVE20', FALSE) AS is_promo\n"
        "    FROM vw_sessions\n"
        f"    {where_sql}\n"
        "),\n"
        "customer_ltv AS (\n"
        "    SELECT customer_id, BOOL_OR(is_promo) AS used_promo, SUM(gross_revenue) AS ltv\n"
        "    FROM filtered_orders\n"
        "    GROUP BY customer_id\n"
        "),\n"
        "customer_agg AS (\n"
        "    SELECT CASE WHEN used_promo THEN 'SAVE20' ELSE 'No promo' END AS grp,\n"
        "           CAST(COUNT(*) AS BIGINT) AS customers, AVG(ltv) AS mean_ltv\n"
        "    FROM customer_ltv\n"
        "    GROUP BY used_promo\n"
        "),\n"
        "order_agg AS (\n"
        "    SELECT CASE WHEN is_promo THEN 'SAVE20' ELSE 'No promo' END AS grp,\n"
        "           CAST(COUNT(*) AS BIGINT) AS orders, AVG(net_margin) AS mean_net_margin\n"
        "    FROM filtered_orders\n"
        "    GROUP BY is_promo\n"
        ")\n"
        "SELECT\n"
        '    COALESCE(c.grp, o.grp) AS "group",\n'
        "    COALESCE(c.customers, 0) AS customers,\n"
        "    COALESCE(o.orders, 0) AS orders,\n"
        "    COALESCE(c.mean_ltv, 0.0) AS mean_ltv,\n"
        "    COALESCE(o.mean_net_margin, 0.0) AS mean_net_margin\n"
        "FROM customer_agg AS c\n"
        "FULL OUTER JOIN order_agg AS o ON o.grp = c.grp\n"
        "ORDER BY CASE WHEN COALESCE(c.grp, o.grp) = 'SAVE20' THEN 0 ELSE 1 END"
    )
    return bi_queries.QueryResult(
        frame=conn.execute(sql, params).df(),
        trace=[
            {
                "label": f"Promo vs non-promo LTV and margin ({segment})",
                "sql": sql,
                "params": params,
            }
        ],
    )


def _promo_regression_segment(
    conn: Any, filters: Filters, *, segment: str
) -> bi_queries.QueryResult:
    where_sql, params = bi_queries.build_filter_clause(
        filters,
        extra_conditions=["order_id IS NOT NULL", "is_wholesale = ?"],
        extra_params=[segment == "wholesale"],
    )
    cols = ", ".join(
        bi_queries._REGRESSION_COL_SQL[name]
        for name in ("net_margin", "promo", "tenure_days", "tier")
    )
    sql = f"SELECT {cols}\nFROM vw_sessions\n{where_sql}\nORDER BY order_id"
    return bi_queries.QueryResult(
        frame=conn.execute(sql, params).df(),
        trace=[
            {
                "label": f"Regression frame: net_margin ({segment})",
                "sql": sql,
                "params": params,
            }
        ],
    )


def aov(
    queries: Queries, filters: Filters, lens: Lens, options: ChartOptions | None = None
) -> Chart:
    periods, window_label, use_windows = _chart_periods(queries, filters, options)
    labels = [q.label for q in periods]
    segment = options.segment if options and options.segment is not None else "all"
    if use_windows:
        summary = queries.run(
            bi_queries.get_aov_windows,
            filters,
            periods[0].start,
            periods[0].end,
            periods[1].start,
            periods[1].end,
            labels[0],
            labels[1],
            segment=segment,
        )
        if segment == "all" and len(summary) < len(labels):
            raise InsufficientDataError(f"no orders match in both {labels[0]} and {labels[1]}")
        if summary.empty:
            raise InsufficientDataError(f"no {segment} orders match in {labels[0]} or {labels[1]}")
        promo = (
            queries.run(bi_queries.get_promo_summary, filters)
            if segment == "all"
            else queries.run(_promo_summary_segment, filters, segment=segment)
        )
    elif segment == "all":
        summary = queries.run(bi_queries.get_aov_quarters, filters, periods=labels)
        if len(summary) < len(labels):
            raise InsufficientDataError(f"no orders match in both {labels[0]} and {labels[1]}")
        promo = queries.run(bi_queries.get_promo_summary, filters)
    else:
        summary = queries.run(_aov_quarters_segment, filters, periods=labels, segment=segment)
        if summary.empty:
            raise InsufficientDataError(f"no {segment} orders match in {labels[0]} or {labels[1]}")
        promo = queries.run(_promo_summary_segment, filters, segment=segment)
    card: Card = {"evidence_level": "descriptive"}
    if len(summary) >= 2:
        card["comparison_window"] = window_label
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
        return data, None, card
    if use_windows:
        orders = queries.run(
            bi_queries.get_order_values_windows,
            filters,
            periods[0].start,
            periods[0].end,
            periods[1].start,
            periods[1].end,
            labels[0],
            labels[1],
            segment=segment,
        )
        frame = (
            queries.run(
                bi_queries.get_regression_frame,
                filters,
                outcome="net_margin",
                predictors=["promo"],
                controls=["tenure_days", "tier"],
                family="ols",
            )
            if segment == "all"
            else queries.run(_promo_regression_segment, filters, segment=segment)
        )
    elif segment == "all":
        orders = queries.run(bi_queries.get_order_values, filters, periods=labels)
        frame = queries.run(
            bi_queries.get_regression_frame,
            filters,
            outcome="net_margin",
            predictors=["promo"],
            controls=["tenure_days", "tier"],
            family="ols",
        )
    else:
        orders = queries.run(_order_values_segment, filters, periods=labels, segment=segment)
        frame = queries.run(_promo_regression_segment, filters, segment=segment)
    active_labels = [str(r.period) for r in summary.itertuples()]
    wholesale = orders[orders["is_wholesale"].astype(bool)]
    wholesale_by_period = {
        label: np.sort(
            orders.loc[
                (orders["period"] == label) & orders["is_wholesale"].astype(bool),
                "gross_revenue",
            ].to_numpy(dtype=float)
        )[::-1].tolist()
        for label in active_labels
    }
    try:
        models = promo_models(frame)
    except InsufficientDataError:  # no promo comparison in this cohort
        if segment == "all":
            return data, None, card
        promo_adjusted = None
    else:
        promo_adjusted = next(c for c in models.adjusted if c.term == "promo").model_dump()
    overlay = {
        "segment": segment,
        "distributions": [_distribution(label, orders) for label in active_labels],
        "wholesale_values": np.sort(wholesale["gross_revenue"].to_numpy(dtype=float))[
            ::-1
        ].tolist(),
        "wholesale_by_period": wholesale_by_period,
        "promo_adjusted": promo_adjusted,
    }
    return data, overlay, card


CHARTS = {
    "trend": trend,
    "channel": channel,
    "campaigns": campaigns,
    "aov": aov,
    "revenue_bridge": revenue_bridge,
}
