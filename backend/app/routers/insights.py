"""Live router for the Wave 6 insight engine (API.md Wave 6 pin 2; L-INSIGHTS).

Endpoints:
- `POST /api/insights/explore`: multi-family BH-FDR dataset scan (NovaCart & uploads)
- `POST /api/insights/what-changed`: window-coherent top-N changes brief (NovaCart & uploads)
- `POST /api/insights/root-cause`: multi-dimension Kitagawa root cause (NovaCart & uploads)
- `POST /api/insights/session-budget`: stateless session BH-FDR controller & SQL audit trail
"""

from __future__ import annotations

import datetime as dt
import math
from typing import Any

import numpy as np
import pandas as pd
from fastapi import APIRouter
from scipy import stats

from app.routers.common import Db, Queries, date_range, open_lab
from app.schemas import (
    DollarImpact,
    ExploreFamily,
    ExploreRequest,
    ExploreResponse,
    Filters,
    RootCauseRequest,
    RootCauseResponse,
    SessionBudgetRequest,
    SessionBudgetResponse,
    SqlTraceEntry,
    StatLabPreset,
    Verdict,
    VerdictUnit,
    WhatChangedRequest,
    WhatChangedResponse,
)
from app.services import InsufficientDataError, bi_queries, kpi_stats, upload_queries
from app.services import inference as inf
from app.services.comparison import ResolvedComparisonWindow
from app.services.insights_budget import compute_session_budget
from app.services.insights_explore import (
    CHANGEPOINT_METHOD,
    ScanCandidate,
    analytic_level_shift,
    analytic_rate_mix_candidate,
    campaign_vs_rest_clustered,
    changepoint_caveat,
    finalize_explore_response,
    novacart_promo_association_candidate,
    numeric_association_candidate,
    segment_vs_rest_candidates,
)
from app.services.insights_root_cause import (
    NOVACART_RC_METRICS,
    DimensionFrame,
    build_root_cause,
    resolve_insights_window,
)
from app.services.insights_what_changed import WindowFindingCandidate, build_what_changed
from app.services.modeling import naive_vs_adjusted
from app.services.profiler import TableProfile

router = APIRouter()

ALL_FAMILIES: tuple[ExploreFamily, ...] = (
    "rate_mix",
    "segment_diff",
    "changepoint",
    "association",
)
CI_LEVEL = 0.95
MINUS = "−"


def _route_options(model: Any) -> dict[str, Any]:
    return {"response_model": model, "response_model_exclude_unset": True}


def _to_trace_entries(raw: list[dict[str, Any]]) -> list[SqlTraceEntry]:
    return [
        SqlTraceEntry(label=str(e["label"]), sql=str(e["sql"]), params=list(e["params"]))
        for e in raw
    ]


def _upload_date_bounds(queries: Queries, filters: Filters) -> tuple[dt.date, dt.date] | None:
    """Clipped `(date_min, date_max)` for an uploaded dataset, or None if it has no date column."""
    assert queries.upload is not None
    profile: TableProfile = queries.upload
    if profile.date_column is None:
        return None
    row = queries.run(upload_queries.get_date_bounds, profile).iloc[0]
    d_min = upload_queries.as_day(row["date_min"])
    d_max = upload_queries.as_day(row["date_max"])
    if d_min is None or d_max is None:
        return None
    if filters.date_from is not None:
        d_min = max(d_min, filters.date_from)
    if filters.date_to is not None:
        d_max = min(d_max, filters.date_to)
    return d_min, d_max


def _window_preset(
    *,
    dataset: str,
    filters: Filters,
    metric: str,
    window: ResolvedComparisonWindow,
    date_col_name: str | None = None,
    ts_metric: str | None = None,
) -> StatLabPreset:
    """Build a valid StatLabPreset matching the resolved comparison window."""
    hyp_metric = "gross_revenue" if (dataset == "novacart" and metric == "aov") else metric
    base = filters.model_copy(update={"dataset": dataset})
    if window.mode == "mom":
        prev_ym = f"{window.previous_from.year:04d}-{window.previous_from.month:02d}"
        curr_ym = f"{window.current_from.year:04d}-{window.current_from.month:02d}"
        gb = "month" if dataset == "novacart" else f"{date_col_name}:month"
        return StatLabPreset(
            module="hypothesis",
            params={"metric": hyp_metric, "group_by": gb, "groups": [prev_ym, curr_ym]},
            filters=base,
        )
    if window.mode == "qoq":
        prev_q = f"{window.previous_from.year:04d}-Q{(window.previous_from.month - 1) // 3 + 1}"
        curr_q = f"{window.current_from.year:04d}-Q{(window.current_from.month - 1) // 3 + 1}"
        gb = "quarter" if dataset == "novacart" else f"{date_col_name}:quarter"
        return StatLabPreset(
            module="hypothesis",
            params={"metric": hyp_metric, "group_by": gb, "groups": [prev_q, curr_q]},
            filters=base,
        )
    window_filters = base.model_copy(
        update={
            "date_from": min(window.previous_from, window.current_from),
            "date_to": max(window.previous_to, window.current_to),
        }
    )
    return StatLabPreset(
        module="timeseries",
        params={"metric": ts_metric or hyp_metric, "freq": "D", "horizon": 30},
        filters=window_filters,
    )


def _welch_arrays(
    a: np.ndarray,
    b: np.ndarray,
    *,
    alpha: float,
    threshold: float | None,
    unit: VerdictUnit,
    method: str,
) -> tuple[Verdict, float]:
    """Fast analytic Welch t-test + optional TOST returning `(Verdict, |t|)`."""
    a_clean = a[np.isfinite(a)]
    b_clean = b[np.isfinite(b)]
    if a_clean.size < 2 or b_clean.size < 2:
        raise InsufficientDataError("need at least 2 observations per group")
    ma, mb = float(a_clean.mean()), float(b_clean.mean())
    va = float(a_clean.var(ddof=1)) / a_clean.size
    vb = float(b_clean.var(ddof=1)) / b_clean.size
    se = math.sqrt(va + vb)
    diff = mb - ma
    if se > 1e-12:
        denom = (va**2 / (a_clean.size - 1)) + (vb**2 / (b_clean.size - 1))
        df = (va + vb) ** 2 / denom if denom > 0 else float(a_clean.size + b_clean.size - 2)
        half = float(stats.t.isf(alpha / 2.0, df)) * se
        lo, hi = diff - half, diff + half
        t_stat = diff / se
        p_val = max(min(float(2.0 * stats.t.sf(abs(t_stat), df)), 1.0), 1e-300)
        tost_p = (
            inf.tost_normal(diff, se, threshold, df=df, alpha=alpha / 2.0).p_value
            if threshold is not None
            else None
        )
    else:
        lo = hi = diff
        t_stat = 0.0
        p_val = 1.0 if abs(diff) <= 1e-12 else 1e-300
        tost_p = (
            0.0
            if (threshold is not None and abs(diff) < threshold)
            else (1.0 if threshold is not None else None)
        )
    v_res = inf.verdict(diff, lo, hi, threshold, p_val, tost_p, ci_level=1.0 - alpha)
    rel_pct = 100.0 * diff / abs(ma) if abs(ma) > 1e-12 else None
    return (
        Verdict(
            state=v_res.state,
            estimate=v_res.estimate,
            ci_low=v_res.ci_low,
            ci_high=v_res.ci_high,
            ci_level=1.0 - alpha,
            relative_pct=rel_pct,
            unit=unit,
            threshold=threshold,
            p_value=p_val,
            tost_p=tost_p,
            method=method,
            basis="mean",
        ),
        abs(t_stat),
    )


def _fmt_signed(value: float, unit: str = "", digits: int = 2) -> str:
    sign = MINUS if value < 0 else "+"
    mag = abs(value)
    if unit == "usd":
        return f"{sign}${mag:,.{digits}f}"
    if unit == "pct":
        return f"{sign}{mag:.{digits}f}%"
    if unit == "pp":
        return f"{sign}{mag:.{digits}f} pp"
    if unit == "ms":
        return f"{sign}{mag:.{digits}f} ms"
    if unit == "usd/day":
        return f"{sign}${mag:,.0f}/day"
    if unit == "sessions/day":
        return f"{sign}{mag:,.1f} sessions/day"
    return f"{sign}{mag:.3g}"


# --- 1. Session multiplicity budget --------------------------------------------------------


@router.post("/api/insights/session-budget", **_route_options(SessionBudgetResponse))
def session_budget(body: SessionBudgetRequest) -> SessionBudgetResponse:
    """Stateless BH-FDR adjustment across all session tests plus concatenated SQL audit trail."""
    return compute_session_budget(body)


# --- 2. Automated root cause ---------------------------------------------------------------


@router.post("/api/insights/root-cause", **_route_options(RootCauseResponse))
def root_cause(body: RootCauseRequest, db: Db) -> RootCauseResponse:
    """Generalized Kitagawa rate-and-mix decomposition across every eligible dimension."""
    queries = open_lab(db, body)
    is_upload = queries.upload is not None

    if not is_upload:
        metric = body.metric
        if metric not in NOVACART_RC_METRICS:
            raise ValueError(
                f"unknown metric {metric!r}; allowed: {', '.join(NOVACART_RC_METRICS)}"
            )
        is_binary, unit, _basis, threshold = NOVACART_RC_METRICS[metric]
        allowed_dims = list(bi_queries.INSIGHTS_DIMENSIONS)
        if body.dimensions is not None:
            if not body.dimensions:
                raise ValueError("dimensions must be non-empty when provided")
            bad = [d for d in body.dimensions if d not in allowed_dims]
            if bad:
                raise ValueError(
                    f"unknown dimension(s) {bad!r}; allowed: {', '.join(allowed_dims)}"
                )
            dims_to_run = list(dict.fromkeys(body.dimensions))
        else:
            dims_to_run = allowed_dims

        d_min, d_max = date_range(queries, body.filters)
        window = resolve_insights_window(
            body.comparison_mode,
            body.comparison_window,
            d_min,
            d_max,
            default_mode="qoq",
            allow_half_split_fallback=False,
        )

        overall_res = bi_queries.get_window_summary(
            queries.conn,
            body.filters,
            window.previous_from,
            window.previous_to,
            window.current_from,
            window.current_to,
        )
        overall_sql = _to_trace_entries(overall_res.trace)

        dim_frames: list[DimensionFrame] = []
        for dim in dims_to_run:
            if is_binary:
                qres = bi_queries.get_dimension_period_binary(
                    queries.conn,
                    body.filters,
                    dim,
                    window.previous_from,
                    window.previous_to,
                    window.current_from,
                    window.current_to,
                )
            else:
                qres = bi_queries.get_dimension_period_continuous(
                    queries.conn,
                    body.filters,
                    metric,
                    dim,
                    window.previous_from,
                    window.previous_to,
                    window.current_from,
                    window.current_to,
                )
            dim_frames.append(
                DimensionFrame(dimension=dim, frame=qres.frame, sql=_to_trace_entries(qres.trace))
            )

        return build_root_cause(
            dataset=body.filters.dataset,
            metric=metric,
            is_binary=is_binary,
            unit=unit,
            threshold=threshold,
            filters=body.filters,
            window=window,
            dimension_frames=dim_frames,
            overall_sql=overall_sql,
        )

    # Uploaded CSV dataset
    profile = queries.upload
    assert profile is not None
    bounds = _upload_date_bounds(queries, body.filters)
    if bounds is None:
        raise InsufficientDataError(
            "root-cause decomposition requires a date column to compare two periods"
        )
    d_min, d_max = bounds
    window = resolve_insights_window(
        body.comparison_mode,
        body.comparison_window,
        d_min,
        d_max,
        default_mode="qoq",
        allow_half_split_fallback=True,
    )

    metric_col = next((c for c in profile.numeric if c.name == body.metric), None)
    if metric_col is None:
        raise ValueError(
            f"unknown metric {body.metric!r}; numeric columns: "
            f"{', '.join(c.name for c in profile.numeric)}"
        )
    groupable = {c.name: c for c in profile.groupable}
    if not groupable:
        raise InsufficientDataError(
            "this dataset has no categorical columns with 2-50 values for root-cause decomposition"
        )
    if body.dimensions is not None:
        if not body.dimensions:
            raise ValueError("dimensions must be non-empty when provided")
        bad = [d for d in body.dimensions if d not in groupable]
        if bad:
            raise ValueError(f"unknown dimension(s) {bad!r}; allowed: {', '.join(groupable)}")
        dims_to_run = list(dict.fromkeys(body.dimensions))
    else:
        dims_to_run = list(groupable.keys())[:8]

    overall_res = upload_queries.get_period_metric_agg(
        queries.conn,
        profile,
        body.filters,
        metric=metric_col,
        prev_start=window.previous_from,
        prev_end=window.previous_to,
        curr_start=window.current_from,
        curr_end=window.current_to,
    )
    overall_sql = _to_trace_entries(overall_res.trace)

    dim_frames = []
    for dim_name in dims_to_run:
        qres = upload_queries.get_period_dimension_agg(
            queries.conn,
            profile,
            body.filters,
            metric=metric_col,
            dimension=groupable[dim_name],
            prev_start=window.previous_from,
            prev_end=window.previous_to,
            curr_start=window.current_from,
            curr_end=window.current_to,
        )
        frame = qres.frame.copy()
        if metric_col.binary:
            frame["successes"] = frame["total_val"].round().astype(int)
        dim_frames.append(
            DimensionFrame(dimension=dim_name, frame=frame, sql=_to_trace_entries(qres.trace))
        )

    assert profile.date_column is not None
    return build_root_cause(
        dataset=body.filters.dataset,
        metric=metric_col.name,
        is_binary=metric_col.binary,
        unit="pp" if metric_col.binary else "units",
        threshold=None,
        filters=body.filters,
        window=window,
        dimension_frames=dim_frames,
        overall_sql=overall_sql,
        date_col_name=profile.date_column.name,
    )


# --- 3. What-changed brief -----------------------------------------------------------------


def _what_changed_novacart(
    queries: Queries,
    filters: Filters,
    window: ResolvedComparisonWindow,
    limit: int,
) -> WhatChangedResponse:
    """Compute strictly window-coherent findings for NovaCart."""
    candidates: list[WindowFindingCandidate] = []
    days_prev = (window.previous_to - window.previous_from).days + 1
    days_curr = (window.current_to - window.current_from).days + 1
    months_curr = max(days_curr / 30.4375, 1.0 / 30.4375)

    # 1. Daily flows (revenue/day, net_margin/day, sessions/day) strictly over window.
    flow_res = bi_queries.get_window_daily_flows(
        queries.conn,
        filters,
        window.previous_from,
        window.previous_to,
        window.current_from,
        window.current_to,
    )
    flow_sql = _to_trace_entries(flow_res.trace)
    prev_days_idx = pd.date_range(window.previous_from, window.previous_to)
    curr_days_idx = pd.date_range(window.current_from, window.current_to)
    cols = ["sessions", "orders", "revenue", "net_margin"]
    if flow_res.frame.empty:
        prev_df = pd.DataFrame(0.0, index=prev_days_idx, columns=cols)
        curr_df = pd.DataFrame(0.0, index=curr_days_idx, columns=cols)
    else:
        indexed = (
            flow_res.frame.set_index(pd.DatetimeIndex(flow_res.frame["date"]))
            .drop(columns="date")[cols]
            .astype(float)
        )
        prev_df = indexed.reindex(prev_days_idx, fill_value=0.0)
        curr_df = indexed.reindex(curr_days_idx, fill_value=0.0)

    sessions_prev, sessions_curr = (
        float(prev_df["sessions"].sum()),
        float(curr_df["sessions"].sum()),
    )
    orders_prev, orders_curr = float(prev_df["orders"].sum()), float(curr_df["orders"].sum())
    rev_curr = float(curr_df["revenue"].sum())
    aov_curr = rev_curr / orders_curr if orders_curr > 0 else 0.0
    conv_curr = orders_curr / sessions_curr if sessions_curr > 0 else 0.0

    # Revenue per day
    rev_fc = kpi_stats.flow_verdict(
        prev_df["revenue"].to_numpy(),
        curr_df["revenue"].to_numpy(),
        prev_df.index,
        curr_df.index,
        kpi_stats.DEFAULT_THRESHOLDS["revenue"],
        enough=min(orders_prev, orders_curr) >= kpi_stats.MIN_N,
    )
    rev_v = Verdict.model_validate(rev_fc.verdict)
    rev_dollar: DollarImpact | None = None
    if rev_v.estimate is not None and rev_v.ci_low is not None and rev_v.ci_high is not None:
        base_monthly = rev_fc.per_day_previous * (days_curr / months_curr)
        rev_dollar = DollarImpact(
            per_month=(rev_v.estimate / 100.0) * base_monthly,
            ci_low=(rev_v.ci_low / 100.0) * base_monthly,
            ci_high=(rev_v.ci_high / 100.0) * base_monthly,
        )
    rev_est_txt = _fmt_signed(rev_v.estimate, "pct") if rev_v.estimate is not None else "n/a"
    candidates.append(
        WindowFindingCandidate(
            id="wc-revenue-per-day",
            category="segment_diff",
            title=(f"Revenue per day moved {rev_est_txt} in {window.label}"),
            summary=(
                f"Daily revenue went from ${rev_fc.per_day_previous:,.2f}/day to "
                f"${rev_fc.per_day_value:,.2f}/day across {days_prev} vs {days_curr} calendar days "
                f"({rev_est_txt} per day)."
            ),
            metric="gross_revenue",
            verdict=rev_v,
            evidence_level="descriptive",
            dollar_impact=rev_dollar,
            effect_magnitude=abs(rev_v.estimate or 0.0),
            investigate=_window_preset(
                dataset=filters.dataset,
                filters=filters,
                metric="gross_revenue",
                window=window,
                ts_metric="revenue",
            ),
            sql=flow_sql,
        )
    )

    # Net profit per day
    nm_fc = kpi_stats.flow_verdict(
        prev_df["net_margin"].to_numpy(),
        curr_df["net_margin"].to_numpy(),
        prev_df.index,
        curr_df.index,
        kpi_stats.DEFAULT_THRESHOLDS["net_margin"],
        enough=min(orders_prev, orders_curr) >= kpi_stats.MIN_N,
    )
    nm_v = Verdict.model_validate(nm_fc.verdict)
    nm_dollar: DollarImpact | None = None
    if nm_v.estimate is not None and nm_v.ci_low is not None and nm_v.ci_high is not None:
        base_monthly = nm_fc.per_day_previous * (days_curr / months_curr)
        nm_dollar = DollarImpact(
            per_month=(nm_v.estimate / 100.0) * base_monthly,
            ci_low=(nm_v.ci_low / 100.0) * base_monthly,
            ci_high=(nm_v.ci_high / 100.0) * base_monthly,
        )
    nm_est_txt = _fmt_signed(nm_v.estimate, "pct") if nm_v.estimate is not None else "n/a"
    candidates.append(
        WindowFindingCandidate(
            id="wc-net-margin-per-day",
            category="segment_diff",
            title=(f"Net profit per day moved {nm_est_txt} in {window.label}"),
            summary=(
                f"Daily net profit moved from ${nm_fc.per_day_previous:,.2f}/day to "
                f"${nm_fc.per_day_value:,.2f}/day ({nm_est_txt} per day)."
            ),
            metric="net_margin",
            verdict=nm_v,
            evidence_level="descriptive",
            dollar_impact=nm_dollar,
            effect_magnitude=abs(nm_v.estimate or 0.0),
            investigate=_window_preset(
                dataset=filters.dataset,
                filters=filters,
                metric="net_margin",
                window=window,
                ts_metric="net_margin",
            ),
            sql=flow_sql,
        )
    )

    # Sessions per day
    sess_fc = kpi_stats.flow_verdict(
        prev_df["sessions"].to_numpy(),
        curr_df["sessions"].to_numpy(),
        prev_df.index,
        curr_df.index,
        kpi_stats.DEFAULT_THRESHOLDS["sessions"],
        enough=min(sessions_prev, sessions_curr) >= kpi_stats.MIN_N,
    )
    sess_v = Verdict.model_validate(sess_fc.verdict)
    sess_dollar: DollarImpact | None = None
    if sess_v.estimate is not None and sess_v.ci_low is not None and sess_v.ci_high is not None:
        base_rev_m = sess_fc.per_day_previous * (days_curr / months_curr) * conv_curr * aov_curr
        sess_dollar = DollarImpact(
            per_month=(sess_v.estimate / 100.0) * base_rev_m,
            ci_low=(sess_v.ci_low / 100.0) * base_rev_m,
            ci_high=(sess_v.ci_high / 100.0) * base_rev_m,
        )
    sess_est_txt = _fmt_signed(sess_v.estimate, "pct") if sess_v.estimate is not None else "n/a"
    candidates.append(
        WindowFindingCandidate(
            id="wc-sessions-per-day",
            category="segment_diff",
            title=(f"Sessions per day moved {sess_est_txt} in {window.label}"),
            summary=(
                f"Daily traffic moved from {sess_fc.per_day_previous:,.1f}/day to "
                f"{sess_fc.per_day_value:,.1f}/day ({days_prev} vs {days_curr} calendar days)."
            ),
            metric="sessions",
            verdict=sess_v,
            evidence_level="descriptive",
            dollar_impact=sess_dollar,
            effect_magnitude=abs(sess_v.estimate or 0.0),
            investigate=StatLabPreset(
                module="timeseries",
                params={"metric": "sessions", "freq": "D", "horizon": 30},
                filters=filters.model_copy(
                    update={
                        "date_from": min(window.previous_from, window.current_from),
                        "date_to": max(window.previous_to, window.current_to),
                    }
                ),
            ),
            sql=flow_sql,
        )
    )

    # 2. Customer-clustered Conversion rate strictly over window
    conv_res = bi_queries.get_window_conversion_clusters(
        queries.conn,
        filters,
        window.previous_from,
        window.previous_to,
        window.current_from,
        window.current_to,
    )
    conv_sql = _to_trace_entries(conv_res.trace)
    prev_clusters = conv_res.frame[conv_res.frame["period_tag"] == "previous"]
    curr_clusters = conv_res.frame[conv_res.frame["period_tag"] == "current"]
    conv_chg = kpi_stats.conversion_verdict(
        prev_clusters, curr_clusters, kpi_stats.DEFAULT_THRESHOLDS["conversion"]
    )
    conv_v = Verdict.model_validate(conv_chg.verdict)
    conv_dollar: DollarImpact | None = None
    if conv_v.estimate is not None and conv_v.ci_low is not None and conv_v.ci_high is not None:
        monthly_sess = sessions_curr / months_curr
        factor = (monthly_sess / 100.0) * aov_curr
        conv_dollar = DollarImpact(
            per_month=conv_v.estimate * factor,
            ci_low=conv_v.ci_low * factor,
            ci_high=conv_v.ci_high * factor,
        )
    conv_est_txt = _fmt_signed(conv_v.estimate, "pp") if conv_v.estimate is not None else "n/a"
    conv_rel_txt = (
        f" ({_fmt_signed(conv_v.relative_pct, 'pct')})" if conv_v.relative_pct is not None else ""
    )
    candidates.append(
        WindowFindingCandidate(
            id="wc-conversion",
            category="rate_mix",
            title=(f"Conversion moved {conv_est_txt}{conv_rel_txt} in {window.label}"),
            summary=(
                f"Conversion moved from {100.0 * orders_prev / max(sessions_prev, 1):.2f}% to "
                f"{100.0 * orders_curr / max(sessions_curr, 1):.2f}%, "
                f"a change of {conv_est_txt}{conv_rel_txt}, "
                f"across {window.label} with customer-clustered standard errors."
            ),
            metric="converted",
            verdict=conv_v,
            evidence_level="descriptive",
            dollar_impact=conv_dollar,
            effect_magnitude=abs(conv_v.estimate or 0.0),
            investigate=_window_preset(
                dataset=filters.dataset,
                filters=filters,
                metric="converted",
                window=window,
                ts_metric="conversion_pct",
            ),
            sql=conv_sql,
        )
    )

    # 3. Retail & All-order AOV strictly over window
    orders_res = bi_queries.get_window_orders(
        queries.conn,
        filters,
        window.previous_from,
        window.previous_to,
        window.current_from,
        window.current_to,
    )
    orders_sql = _to_trace_entries(orders_res.trace)
    if not orders_res.frame.empty:
        of = orders_res.frame
        of_prev = of[of["period_tag"] == "previous"]
        of_curr = of[of["period_tag"] == "current"]
        retail_prev = of_prev.loc[~of_prev["is_wholesale"].astype(bool), "gross_revenue"].to_numpy(
            dtype=float
        )
        retail_curr = of_curr.loc[~of_curr["is_wholesale"].astype(bool), "gross_revenue"].to_numpy(
            dtype=float
        )
        if retail_prev.size >= 2 and retail_curr.size >= 2:
            aov_v, aov_t = _welch_arrays(
                retail_prev,
                retail_curr,
                alpha=0.05,
                threshold=kpi_stats.DEFAULT_THRESHOLDS["aov"],
                unit="usd",
                method=(
                    "Welch t-test on retail order values (wholesale excluded; orders treated "
                    "as independent)"
                ),
            )
            monthly_retail = retail_curr.size / months_curr
            aov_dollar = (
                DollarImpact(
                    per_month=(aov_v.estimate or 0.0) * monthly_retail,
                    ci_low=(aov_v.ci_low or 0.0) * monthly_retail,
                    ci_high=(aov_v.ci_high or 0.0) * monthly_retail,
                )
                if aov_v.estimate is not None
                else None
            )
            candidates.append(
                WindowFindingCandidate(
                    id="wc-retail-aov",
                    category="segment_diff",
                    title=(
                        f"Retail AOV moved {_fmt_signed(aov_v.estimate or 0.0, 'usd')} in "
                        f"{window.label}"
                    ),
                    summary=(
                        f"Retail mean order value moved from ${retail_prev.mean():,.2f} to "
                        f"${retail_curr.mean():,.2f} (median ${np.median(retail_prev):,.2f} → "
                        f"${np.median(retail_curr):,.2f}) in {window.label}."
                    ),
                    metric="gross_revenue",
                    verdict=aov_v,
                    evidence_level="descriptive",
                    dollar_impact=aov_dollar,
                    effect_magnitude=aov_t,
                    investigate=StatLabPreset(
                        module="distribution",
                        params={
                            "metric": "gross_revenue",
                            "trim_pct": 0,
                            "segment": "retail",
                            "qq": "lognormal",
                        },
                        filters=filters.model_copy(
                            update={
                                "date_from": window.current_from,
                                "date_to": window.current_to,
                            }
                        ),
                    ),
                    sql=orders_sql,
                )
            )

    # 4. Channel mix shift strictly over window
    ch_res = bi_queries.get_dimension_period_binary(
        queries.conn,
        filters,
        "channel",
        window.previous_from,
        window.previous_to,
        window.current_from,
        window.current_to,
    )
    ch_cand = analytic_rate_mix_candidate(
        finding_id="wc-channel-mix",
        dimension="channel",
        metric="converted",
        is_binary=True,
        unit="pp",
        threshold=kpi_stats.DEFAULT_THRESHOLDS["conversion"],
        frame=ch_res.frame,
        window=window,
        investigate=_window_preset(
            dataset=filters.dataset,
            filters=filters,
            metric="converted",
            window=window,
            ts_metric="conversion_pct",
        ),
        sql=_to_trace_entries(ch_res.trace),
        alpha=0.05,
        monthly_volume=sessions_curr / months_curr,
        aov_usd=aov_curr,
    )
    if ch_cand is not None:
        candidates.append(
            WindowFindingCandidate(
                id=ch_cand.id,
                category="rate_mix",
                title=ch_cand.title,
                summary=ch_cand.summary,
                metric=ch_cand.metric,
                verdict=ch_cand.verdict,
                evidence_level=ch_cand.evidence_level,
                dollar_impact=ch_cand.dollar_impact,
                effect_magnitude=ch_cand.standardized_effect,
                investigate=ch_cand.investigate,
                sql=ch_cand.sql,
            )
        )

    # 5. Changepoint check: ONLY include if a detected step date falls strictly inside
    # [window.current_from, window.current_to] (strict window coherence rule!).
    lat_res = bi_queries.get_daily_series(
        queries.conn, filters, metric="checkout_latency_ms", split_by_device=True
    )
    if not lat_res.frame.empty:
        for dev in sorted(str(d) for d in lat_res.frame["device"].unique()):
            sub = lat_res.frame[lat_res.frame["device"] == dev]
            series = pd.Series(
                sub["value"].to_numpy(dtype=float), index=pd.DatetimeIndex(sub["date"])
            )
            try:
                step = analytic_level_shift(series, alpha=0.05)
            except InsufficientDataError:
                continue
            if window.current_from <= step.split_date <= window.current_to:
                tost_p = inf.tost_normal(
                    step.estimate,
                    max((step.ci_high - step.ci_low) / (2.0 * 1.959964), 1e-9),
                    25.0,
                    alpha=0.025,
                ).p_value
                v_res = inf.verdict(
                    step.estimate,
                    step.ci_low,
                    step.ci_high,
                    25.0,
                    step.p_value,
                    tost_p,
                    ci_level=0.95,
                )
                step_v = Verdict(
                    state=v_res.state,
                    estimate=v_res.estimate,
                    ci_low=v_res.ci_low,
                    ci_high=v_res.ci_high,
                    ci_level=0.95,
                    relative_pct=step.relative_pct,
                    unit="ms",
                    threshold=25.0,
                    p_value=step.p_value,
                    tost_p=tost_p,
                    method=CHANGEPOINT_METHOD,
                    basis="mean",
                )
                if dev == "mobile" and "desktop" in set(lat_res.frame["device"].astype(str)):
                    preset = StatLabPreset(
                        module="event_impact",
                        params={
                            "metric": "checkout_latency_ms",
                            "event_date": step.split_date.isoformat(),
                            "segment_by": "device",
                            "treated": "mobile",
                            "control": "desktop",
                        },
                        filters=filters.model_copy(),
                    )
                    ev_lvl = "quasi_experimental"
                else:
                    preset = StatLabPreset(
                        module="timeseries",
                        params={"metric": "checkout_latency_ms", "freq": "D", "horizon": 30},
                        filters=filters.model_copy(update={"devices": [dev]}),
                    )
                    ev_lvl = "descriptive"
                rel_txt = (
                    f" ({_fmt_signed(step.relative_pct, 'pct')})"
                    if step.relative_pct is not None
                    else ""
                )
                candidates.append(
                    WindowFindingCandidate(
                        id=f"wc-cp-latency-{dev}",
                        category="changepoint",
                        title=(
                            f"{dev.capitalize()} checkout latency stepped "
                            f"{_fmt_signed(step.estimate, 'ms')}{rel_txt} on "
                            f"{step.split_date.isoformat()} (inside {window.label})"
                        ),
                        summary=(
                            f"{dev.capitalize()} checkout latency stepped "
                            f"{_fmt_signed(step.estimate, 'ms')}{rel_txt} starting "
                            f"{step.split_date.isoformat()} "
                            f"(95% CI [{_fmt_signed(step.ci_low, 'ms')}, "
                            f"{_fmt_signed(step.ci_high, 'ms')}])."
                        ),
                        metric="checkout_latency_ms",
                        verdict=step_v,
                        evidence_level=ev_lvl,
                        dollar_impact=None,
                        effect_magnitude=step.standardized_effect,
                        investigate=preset,
                        sql=_to_trace_entries(lat_res.trace),
                    )
                )

    summary_res = bi_queries.get_window_summary(
        queries.conn,
        filters,
        window.previous_from,
        window.previous_to,
        window.current_from,
        window.current_to,
    )
    return build_what_changed(
        dataset=filters.dataset,
        window=window,
        candidates=candidates,
        limit=limit,
        top_sql=_to_trace_entries(summary_res.trace),
    )


def _what_changed_upload(
    queries: Queries,
    filters: Filters,
    window: ResolvedComparisonWindow,
    limit: int,
) -> WhatChangedResponse:
    """Compute strictly window-coherent findings for an uploaded CSV."""
    profile = queries.upload
    assert profile is not None and profile.date_column is not None
    date_col = profile.date_column.name
    candidates: list[WindowFindingCandidate] = []
    top_sql: list[SqlTraceEntry] = []

    # 1. Daily row volume change
    rows_res = upload_queries.get_window_daily_rows(
        queries.conn,
        profile,
        filters,
        prev_start=window.previous_from,
        prev_end=window.previous_to,
        curr_start=window.current_from,
        curr_end=window.current_to,
    )
    top_sql.extend(_to_trace_entries(rows_res.trace))
    prev_idx = pd.date_range(window.previous_from, window.previous_to)
    curr_idx = pd.date_range(window.current_from, window.current_to)
    if not rows_res.frame.empty:
        s = rows_res.frame.set_index(pd.DatetimeIndex(rows_res.frame["date"]))["n_rows"].astype(
            float
        )
        prev_s = s.reindex(prev_idx, fill_value=0.0)
        curr_s = s.reindex(curr_idx, fill_value=0.0)
        fc = kpi_stats.flow_verdict(
            prev_s.to_numpy(),
            curr_s.to_numpy(),
            prev_s.index,
            curr_s.index,
            5.0,
            enough=min(float(prev_s.sum()), float(curr_s.sum())) >= 10,
        )
        rv = Verdict.model_validate(fc.verdict)
        est_txt = _fmt_signed(rv.estimate, "pct") if rv.estimate is not None else "n/a"
        candidates.append(
            WindowFindingCandidate(
                id="wc-upload-rows",
                category="segment_diff",
                title=f"Daily rows moved {est_txt} in {window.label}",
                summary=(
                    f"Average rows per day moved from {fc.per_day_previous:,.1f} to "
                    f"{fc.per_day_value:,.1f} across {window.label}."
                ),
                metric="rows",
                verdict=rv,
                evidence_level="descriptive",
                dollar_impact=None,
                effect_magnitude=abs(rv.estimate or 0.0),
                investigate=StatLabPreset(
                    module="timeseries",
                    params={"metric": "rows", "freq": "D", "horizon": 30},
                    filters=filters.model_copy(),
                ),
                sql=_to_trace_entries(rows_res.trace),
            )
        )

    # 2. Numeric columns across the window
    for col in profile.numeric[:6]:
        qres = upload_queries.get_period_metric_agg(
            queries.conn,
            profile,
            filters,
            metric=col,
            prev_start=window.previous_from,
            prev_end=window.previous_to,
            curr_start=window.current_from,
            curr_end=window.current_to,
        )
        by_tag = {str(r["period_tag"]): r for r in qres.frame.to_dict("records")}
        p_row, c_row = by_tag.get("previous"), by_tag.get("current")
        if not p_row or not c_row:
            continue
        na, nb = int(p_row["n"]), int(c_row["n"])
        if na < 2 or nb < 2:
            continue
        sql_t = _to_trace_entries(qres.trace)
        if col.binary:
            ka = max(0, min(int(round(float(p_row["total_val"] or 0.0))), na))
            kb = max(0, min(int(round(float(c_row["total_val"] or 0.0))), nb))
            pd_res = inf.proportion_difference(ka, na, kb, nb, alpha=0.05)
            v_res = inf.verdict(
                pd_res.diff_pp, pd_res.ci_low_pp, pd_res.ci_high_pp, None, pd_res.p_value, None
            )
            v = Verdict(
                state=v_res.state,
                estimate=v_res.estimate,
                ci_low=v_res.ci_low,
                ci_high=v_res.ci_high,
                ci_level=0.95,
                relative_pct=pd_res.relative_pct,
                unit="pp",
                threshold=None,
                p_value=max(min(pd_res.p_value, 1.0), 1e-300),
                tost_p=None,
                method="Newcombe hybrid score interval and test",
                basis="rate",
            )
            mag = abs(pd_res.z) if math.isfinite(pd_res.z) else 0.0
            est_txt = _fmt_signed(pd_res.diff_pp, "pp")
        else:
            ma, mb = float(p_row["mean_val"] or 0.0), float(c_row["mean_val"] or 0.0)
            va = max(float(p_row["var_val"] or 0.0), 0.0) / na
            vb = max(float(c_row["var_val"] or 0.0), 0.0) / nb
            se = math.sqrt(va + vb)
            diff = mb - ma
            if se > 1e-12:
                denom = (va**2 / (na - 1)) + (vb**2 / (nb - 1))
                df = (va + vb) ** 2 / denom if denom > 0 else float(na + nb - 2)
                half = float(stats.t.isf(0.025, df)) * se
                lo, hi = diff - half, diff + half
                t_stat = diff / se
                p_val = max(min(float(2.0 * stats.t.sf(abs(t_stat), df)), 1.0), 1e-300)
            else:
                lo = hi = diff
                t_stat = 0.0
                p_val = 1.0 if abs(diff) <= 1e-12 else 1e-300
            v_res = inf.verdict(diff, lo, hi, None, p_val, None)
            v = Verdict(
                state=v_res.state,
                estimate=v_res.estimate,
                ci_low=v_res.ci_low,
                ci_high=v_res.ci_high,
                ci_level=0.95,
                relative_pct=100.0 * diff / abs(ma) if abs(ma) > 1e-12 else None,
                unit="units",
                threshold=None,
                p_value=p_val,
                tost_p=None,
                method="Welch two-sample t-test",
                basis="mean",
            )
            mag = abs(t_stat)
            est_txt = _fmt_signed(diff)

        candidates.append(
            WindowFindingCandidate(
                id=f"wc-upload-{col.name}",
                category="segment_diff",
                title=f"{col.name} moved {est_txt} in {window.label}",
                summary=(
                    f"{col.name} moved {est_txt} across {window.label} "
                    f"(n = {na:,} previous vs {nb:,} current)."
                ),
                metric=col.name,
                verdict=v,
                evidence_level="descriptive",
                dollar_impact=None,
                effect_magnitude=mag,
                investigate=_window_preset(
                    dataset=filters.dataset,
                    filters=filters,
                    metric=col.name,
                    window=window,
                    date_col_name=date_col,
                ),
                sql=sql_t,
            )
        )

    return build_what_changed(
        dataset=filters.dataset,
        window=window,
        candidates=candidates,
        limit=limit,
        top_sql=top_sql,
    )


@router.post("/api/insights/what-changed", **_route_options(WhatChangedResponse))
def what_changed(body: WhatChangedRequest, db: Db) -> WhatChangedResponse:
    """Top N movements strictly scoped to the active comparison window."""
    queries = open_lab(db, body)
    if queries.upload is None:
        d_min, d_max = date_range(queries, body.filters)
        window = resolve_insights_window(
            body.comparison_mode,
            body.comparison_window,
            d_min,
            d_max,
            default_mode="mom",
            allow_half_split_fallback=False,
        )
        return _what_changed_novacart(queries, body.filters, window, body.limit)

    bounds = _upload_date_bounds(queries, body.filters)
    if bounds is None:
        raise InsufficientDataError(
            "What-changed brief requires a date column to compare two periods"
        )
    window = resolve_insights_window(
        body.comparison_mode,
        body.comparison_window,
        bounds[0],
        bounds[1],
        default_mode="mom",
        allow_half_split_fallback=True,
    )
    return _what_changed_upload(queries, body.filters, window, body.limit)


# --- 4. Explore mode -----------------------------------------------------------------------


def _explore_novacart(
    queries: Queries,
    body: ExploreRequest,
    families: set[ExploreFamily],
) -> ExploreResponse:
    filters = body.filters
    alpha = float(body.alpha)
    min_n = int(body.min_n)
    d_min, d_max = date_range(queries, filters)
    span_months = max(((d_max - d_min).days + 1) / 30.4375, 1.0)

    # Resolve comparison window for period families (default QoQ on NovaCart; if user passes
    # explicit mode/window, enforce its exact errors).
    window: ResolvedComparisonWindow | None = None
    if body.comparison_mode is not None or body.comparison_window is not None:
        window = resolve_insights_window(
            body.comparison_mode,
            body.comparison_window,
            d_min,
            d_max,
            default_mode="qoq",
            allow_half_split_fallback=False,
        )
    else:
        for candidate_mode in ("qoq", "mom"):
            try:
                window = resolve_insights_window(
                    None,
                    None,
                    d_min,
                    d_max,
                    default_mode=candidate_mode,
                    allow_half_split_fallback=False,
                )
                break
            except InsufficientDataError:
                continue

    # Overview SQL & baseline volume/AOV for dollar impact scaling.
    monthly_res = bi_queries.get_monthly_kpis(queries.conn, filters)
    top_sql = _to_trace_entries(monthly_res.trace)
    total_sessions = (
        float(monthly_res.frame["sessions"].sum()) if not monthly_res.frame.empty else 0.0
    )
    total_orders = float(monthly_res.frame["orders"].sum()) if not monthly_res.frame.empty else 0.0
    total_rev = float(monthly_res.frame["revenue"].sum()) if not monthly_res.frame.empty else 0.0
    avg_aov = total_rev / total_orders if total_orders > 0 else 0.0
    monthly_sessions = total_sessions / span_months

    candidates: list[ScanCandidate] = []

    # ---- Family 1: rate_mix ----
    if "rate_mix" in families and window is not None:
        win_days = (window.current_to - window.current_from).days + 1
        win_months = max(win_days / 30.4375, 1.0 / 30.4375)
        for dim in bi_queries.INSIGHTS_DIMENSIONS:
            qres = bi_queries.get_dimension_period_binary(
                queries.conn,
                filters,
                dim,
                window.previous_from,
                window.previous_to,
                window.current_from,
                window.current_to,
            )
            curr_sess = (
                float(qres.frame.loc[qres.frame["period_tag"] == "current", "n"].sum())
                if not qres.frame.empty
                else 0.0
            )
            cand = analytic_rate_mix_candidate(
                finding_id=f"exp-ratemix-{dim}",
                dimension=dim,
                metric="converted",
                is_binary=True,
                unit="pp",
                threshold=0.5,
                frame=qres.frame,
                window=window,
                investigate=_window_preset(
                    dataset=filters.dataset,
                    filters=filters,
                    metric="converted",
                    window=window,
                    ts_metric="conversion_pct",
                ),
                sql=_to_trace_entries(qres.trace),
                alpha=alpha,
                monthly_volume=curr_sess / win_months if curr_sess > 0 else monthly_sessions,
                aov_usd=avg_aov,
            )
            if cand is not None:
                candidates.append(cand)

    # ---- Family 2: segment_diff ----
    if "segment_diff" in families:
        # 2a. Period-over-period comparisons on the active window (conversion, AOV, net_margin)
        if window is not None:
            win_days = (window.current_to - window.current_from).days + 1
            win_months = max(win_days / 30.4375, 1.0 / 30.4375)

            orders_res = bi_queries.get_window_orders(
                queries.conn,
                filters,
                window.previous_from,
                window.previous_to,
                window.current_from,
                window.current_to,
            )
            if not orders_res.frame.empty:
                of = orders_res.frame
                prev_o = of[of["period_tag"] == "previous"]
                curr_o = of[of["period_tag"] == "current"]
                orders_sql = _to_trace_entries(orders_res.trace)

                # All-order AOV (catches Q3 wholesale jump with Welch t-test)
                if len(prev_o) >= 2 and len(curr_o) >= 2:
                    a_rev = prev_o["gross_revenue"].to_numpy(dtype=float)
                    b_rev = curr_o["gross_revenue"].to_numpy(dtype=float)
                    v_aov, t_aov = _welch_arrays(
                        a_rev,
                        b_rev,
                        alpha=alpha,
                        threshold=5.0,
                        unit="usd",
                        method=(
                            "Welch two-sample t-test on order values (orders treated as "
                            "independent; a few wholesale orders can dominate the mean)"
                        ),
                    )
                    med_prev, med_curr = float(np.median(a_rev)), float(np.median(b_rev))
                    med_chg_pct = 100.0 * (med_curr / med_prev - 1.0) if med_prev > 0 else 0.0
                    n_wh = int(curr_o["is_wholesale"].astype(bool).sum())
                    monthly_ord = b_rev.size / win_months
                    dollar_aov = DollarImpact(
                        per_month=(v_aov.estimate or 0.0) * monthly_ord,
                        ci_low=(v_aov.ci_low or 0.0) * monthly_ord,
                        ci_high=(v_aov.ci_high or 0.0) * monthly_ord,
                    )
                    rel_txt = (
                        f" ({_fmt_signed(v_aov.relative_pct, 'pct')})"
                        if v_aov.relative_pct is not None
                        else ""
                    )
                    wh_note = (
                        f" Includes {n_wh} wholesale order(s) pulling the mean up while median "
                        f"moved {_fmt_signed(med_chg_pct, 'pct', 1)}."
                        if n_wh > 0
                        else f" Median order value moved {_fmt_signed(med_chg_pct, 'pct', 1)}."
                    )
                    aov_est_fmt = _fmt_signed(v_aov.estimate or 0.0, "usd")
                    candidates.append(
                        ScanCandidate(
                            id="exp-segment-aov-window",
                            family="segment_diff",
                            title=(
                                f"Mean order value moved {aov_est_fmt}"
                                f"{rel_txt} in {window.label} while median moved "
                                f"{_fmt_signed(med_chg_pct, 'pct', 1)}"
                            ),
                            summary=(
                                f"Mean order value changed from ${a_rev.mean():,.2f} to "
                                f"${b_rev.mean():,.2f} in {window.label}.{wh_note}"
                            ),
                            metric="gross_revenue",
                            dimension="quarter" if window.mode == "qoq" else "month",
                            segment=window.label.split(" vs ")[0],
                            verdict=v_aov,
                            evidence_level="descriptive",
                            p_value=v_aov.p_value,
                            dollar_impact=dollar_aov,
                            standardized_effect=t_aov,
                            small_cell=min(a_rev.size, b_rev.size) < min_n,
                            adjusted_estimate=None,
                            investigate=StatLabPreset(
                                module="distribution",
                                params={
                                    "metric": "gross_revenue",
                                    "trim_pct": 0,
                                    "segment": "all",
                                    "qq": "lognormal",
                                },
                                filters=filters.model_copy(
                                    update={
                                        "date_from": window.current_from,
                                        "date_to": window.current_to,
                                    }
                                ),
                            ),
                            sql=orders_sql,
                        )
                    )

                    # Net margin per order across window
                    a_nm = prev_o["net_margin"].to_numpy(dtype=float)
                    b_nm = curr_o["net_margin"].to_numpy(dtype=float)
                    v_nm, t_nm = _welch_arrays(
                        a_nm,
                        b_nm,
                        alpha=alpha,
                        threshold=5.0,
                        unit="usd",
                        method=(
                            "Welch two-sample t-test on order net margin (orders treated as "
                            "independent)"
                        ),
                    )
                    dollar_nm = DollarImpact(
                        per_month=(v_nm.estimate or 0.0) * monthly_ord,
                        ci_low=(v_nm.ci_low or 0.0) * monthly_ord,
                        ci_high=(v_nm.ci_high or 0.0) * monthly_ord,
                    )
                    candidates.append(
                        ScanCandidate(
                            id="exp-segment-margin-window",
                            family="segment_diff",
                            title=(
                                f"Mean net profit per order moved "
                                f"{_fmt_signed(v_nm.estimate or 0.0, 'usd')} in {window.label}"
                            ),
                            summary=(
                                f"Average net profit per order moved from ${a_nm.mean():,.2f} to "
                                f"${b_nm.mean():,.2f} across {window.label}."
                            ),
                            metric="net_margin",
                            dimension="quarter" if window.mode == "qoq" else "month",
                            segment=window.label.split(" vs ")[0],
                            verdict=v_nm,
                            evidence_level="descriptive",
                            p_value=v_nm.p_value,
                            dollar_impact=dollar_nm,
                            standardized_effect=t_nm,
                            small_cell=min(a_nm.size, b_nm.size) < min_n,
                            adjusted_estimate=None,
                            investigate=_window_preset(
                                dataset=filters.dataset,
                                filters=filters,
                                metric="net_margin",
                                window=window,
                                ts_metric="net_margin",
                            ),
                            sql=orders_sql,
                        )
                    )

        # 2b. Campaign scan with within-channel hierarchical shrinkage & small-cell floor
        camp_res = bi_queries.get_campaigns(queries.conn, filters)
        camp_df = camp_res.frame
        if not camp_df.empty:
            camp_df = camp_df[camp_df["sessions"] > 0].reset_index(drop=True)
        if len(camp_df) >= 3:
            # Customers repeat across sessions and campaigns: test each campaign with a
            # customer-clustered standard error, not a binomial one (W7a).
            cluster_res = bi_queries.get_campaign_conversion_clusters(queries.conn, filters)
            cluster_frame = cluster_res.frame
            camp_sql = _to_trace_entries([*camp_res.trace, *cluster_res.trace])
            k_arr = camp_df["orders"].to_numpy(dtype=float)
            n_arr = camp_df["sessions"].to_numpy(dtype=float)
            pooled = float(k_arr.sum() / n_arr.sum())
            shrunk_by_name: dict[str, float] = {}
            try:
                hier = inf.hierarchical_shrinkage(
                    k_arr,
                    n_arr,
                    [str(c) for c in camp_df["channel"]],
                    labels=[str(n) for n in camp_df["campaign_name"]],
                    n_draws=1000,
                    alpha=alpha,
                )
                shrunk_by_name = {u.label: u.adjusted_pct for u in hier.units}
            except (InsufficientDataError, ValueError):
                shrunk_by_name = {}

            total_camp_n = int(n_arr.sum())
            for row in camp_df.to_dict("records"):
                cname = str(row["campaign_name"])
                ni, ki = int(row["sessions"]), int(row["orders"])
                rest_n = total_camp_n - ni
                if ni < 1 or rest_n < 1:
                    continue
                is_small = ni < min_n
                raw_pct = 100.0 * ki / ni
                adj_pct = shrunk_by_name.get(cname, 100.0 * pooled)
                # Not caught: both sides have sessions (checked above), so a failure means the
                # two queries disagree, and skipping would silently shrink the BH family.
                test = campaign_vs_rest_clustered(
                    cluster_frame, int(row["campaign_id"]), alpha=alpha, threshold_pp=0.5
                )
                p_camp = test.p_value
                tost_p = test.tost_p
                v_res = inf.verdict(
                    test.diff_pp,
                    test.ci_low_pp,
                    test.ci_high_pp,
                    0.5,
                    p_camp,
                    tost_p,
                    ci_level=1.0 - alpha,
                )
                v_camp = Verdict(
                    state=v_res.state,
                    estimate=v_res.estimate,
                    ci_low=v_res.ci_low,
                    ci_high=v_res.ci_high,
                    ci_level=1.0 - alpha,
                    relative_pct=test.relative_pct,
                    unit="pp",
                    threshold=0.5,
                    p_value=p_camp,
                    tost_p=tost_p,
                    method=(
                        f"{test.method}; small campaigns also get within-channel "
                        "hierarchical shrinkage"
                    ),
                    basis="rate",
                )
                if is_small:
                    title = (
                        f"{cname} shows {raw_pct:.1f}% raw conversion on only {ni} sessions — "
                        f"adjusted to {adj_pct:.1f}%"
                    )
                    summary = (
                        f"This campaign falls below the minimum sample floor (n = {ni} < {min_n}). "
                        f"Within-channel hierarchical shrinkage pulls its rate to {adj_pct:.2f}%."
                    )
                else:
                    title = (
                        f"Campaign {cname} converted at {raw_pct:.1f}% "
                        f"({_fmt_signed(test.diff_pp, 'pp')} vs other campaigns)"
                    )
                    summary = (
                        f"{cname} recorded {ki:,}/{ni:,} orders ({raw_pct:.2f}% raw, "
                        f"{adj_pct:.2f}% channel-adjusted) vs {100.0 * pooled:.2f}% pooled."
                    )
                candidates.append(
                    ScanCandidate(
                        id=f"exp-campaign-{int(row['campaign_id'])}",
                        family="segment_diff",
                        title=title,
                        summary=summary,
                        metric="converted",
                        dimension="campaign_name",
                        segment=cname,
                        verdict=v_camp,
                        evidence_level="descriptive",
                        p_value=p_camp,
                        dollar_impact=None,
                        standardized_effect=(
                            abs(test.statistic) if math.isfinite(test.statistic) else 0.0
                        ),
                        small_cell=is_small,
                        adjusted_estimate=round(adj_pct, 2) if is_small else None,
                        investigate=StatLabPreset(
                            module="hypothesis",
                            params={"metric": "converted", "group_by": "campaign_name"},
                            filters=filters.model_copy(),
                        ),
                        sql=camp_sql,
                    )
                )

    # ---- Family 3: changepoint ----
    if "changepoint" in families:
        # 3a. Daily checkout latency split by device (mobile, desktop, tablet)
        lat_res = bi_queries.get_daily_series(
            queries.conn, filters, metric="checkout_latency_ms", split_by_device=True
        )
        lat_sql = _to_trace_entries(lat_res.trace)
        if not lat_res.frame.empty:
            devs = sorted(str(d) for d in lat_res.frame["device"].unique())
            has_desktop = "desktop" in devs
            for dev in devs:
                sub = lat_res.frame[lat_res.frame["device"] == dev]
                series = pd.Series(
                    sub["value"].to_numpy(dtype=float), index=pd.DatetimeIndex(sub["date"])
                )
                try:
                    step = analytic_level_shift(series, alpha=alpha)
                except InsufficientDataError:
                    continue
                se = max(
                    (step.ci_high - step.ci_low) / (2.0 * float(stats.norm.isf(alpha / 2.0))), 1e-9
                )
                tost_p = inf.tost_normal(step.estimate, se, 25.0, alpha=alpha / 2.0).p_value
                v_res = inf.verdict(
                    step.estimate,
                    step.ci_low,
                    step.ci_high,
                    25.0,
                    step.p_value,
                    tost_p,
                    ci_level=1.0 - alpha,
                )
                v_cp = Verdict(
                    state=v_res.state,
                    estimate=v_res.estimate,
                    ci_low=v_res.ci_low,
                    ci_high=v_res.ci_high,
                    ci_level=1.0 - alpha,
                    relative_pct=step.relative_pct,
                    unit="ms",
                    threshold=25.0,
                    p_value=step.p_value,
                    tost_p=tost_p,
                    method=CHANGEPOINT_METHOD,
                    basis="mean",
                )
                can_did = (
                    dev == "mobile" and has_desktop and step.pre_days >= 14 and step.post_days >= 14
                )
                if can_did:
                    preset = StatLabPreset(
                        module="event_impact",
                        params={
                            "metric": "checkout_latency_ms",
                            "event_date": step.split_date.isoformat(),
                            "segment_by": "device",
                            "treated": "mobile",
                            "control": "desktop",
                        },
                        filters=filters.model_copy(),
                    )
                    ev_lvl = "quasi_experimental"
                else:
                    preset = StatLabPreset(
                        module="timeseries",
                        params={"metric": "checkout_latency_ms", "freq": "D", "horizon": 30},
                        filters=filters.model_copy(update={"devices": [dev]}),
                    )
                    ev_lvl = "descriptive"
                rel_txt = (
                    f" ({_fmt_signed(step.relative_pct, 'pct')})"
                    if step.relative_pct is not None
                    else ""
                )
                candidates.append(
                    ScanCandidate(
                        id=f"exp-changepoint-{dev}-latency",
                        family="changepoint",
                        title=(
                            f"{dev.capitalize()} checkout latency stepped "
                            f"{_fmt_signed(step.estimate, 'ms')}{rel_txt} on "
                            f"{step.split_date.strftime('%b %d, %Y')}"
                        ),
                        summary=(
                            f"Checkout latency on {dev} moved by "
                            f"{_fmt_signed(step.estimate, 'ms')}{rel_txt} starting "
                            f"{step.split_date.isoformat()} "
                            f"(95% CI [{_fmt_signed(step.ci_low, 'ms')}, "
                            f"{_fmt_signed(step.ci_high, 'ms')}]; whole date range). "
                            f"{changepoint_caveat(step)}"
                        ),
                        metric="checkout_latency_ms",
                        dimension="device",
                        segment=dev,
                        verdict=v_cp,
                        evidence_level=ev_lvl,
                        p_value=step.p_value,
                        dollar_impact=None,
                        standardized_effect=step.standardized_effect,
                        small_cell=False,
                        adjusted_estimate=None,
                        investigate=preset,
                        sql=lat_sql,
                    )
                )

        # 3b. Whole-series daily KPIs (sessions, conversion_pct, revenue, aov)
        for ts_metric, unit, threshold, ts_label, ts_unit_txt in (
            ("sessions", "count", None, "sessions", "sessions/day"),
            ("conversion_pct", "pp", 0.5, "conversion rate", "pp"),
            ("revenue", "usd", None, "revenue", "usd/day"),
            ("aov", "usd", 5.0, "average order value", "usd"),
        ):
            ts_res = bi_queries.get_daily_series(queries.conn, filters, metric=ts_metric)
            if ts_res.frame.empty:
                continue
            series = pd.Series(
                ts_res.frame["value"].to_numpy(dtype=float),
                index=pd.DatetimeIndex(ts_res.frame["date"]),
            )
            try:
                step = analytic_level_shift(series, alpha=alpha)
            except InsufficientDataError:
                continue
            se = max(
                (step.ci_high - step.ci_low) / (2.0 * float(stats.norm.isf(alpha / 2.0))), 1e-9
            )
            tost_p = (
                inf.tost_normal(step.estimate, se, threshold, alpha=alpha / 2.0).p_value
                if threshold is not None
                else None
            )
            v_res = inf.verdict(
                step.estimate,
                step.ci_low,
                step.ci_high,
                threshold,
                step.p_value,
                tost_p,
                ci_level=1.0 - alpha,
            )
            v_ts = Verdict(
                state=v_res.state,
                estimate=v_res.estimate,
                ci_low=v_res.ci_low,
                ci_high=v_res.ci_high,
                ci_level=1.0 - alpha,
                relative_pct=step.relative_pct,
                unit=unit,
                threshold=threshold,
                p_value=step.p_value,
                tost_p=tost_p,
                method=CHANGEPOINT_METHOD,
                basis="mean",
            )
            candidates.append(
                ScanCandidate(
                    id=f"exp-changepoint-{ts_metric}",
                    family="changepoint",
                    title=(
                        f"Daily {ts_label} stepped "
                        f"{_fmt_signed(step.estimate, ts_unit_txt)} "
                        f"around {step.split_date.strftime('%b %d, %Y')}"
                    ),
                    summary=(
                        f"Daily {ts_label} moved by "
                        f"{_fmt_signed(step.estimate, ts_unit_txt)} from "
                        f"{step.split_date.isoformat()} onward, after allowing for trend and "
                        f"day-of-week effects (95% CI [{_fmt_signed(step.ci_low, ts_unit_txt)}, "
                        f"{_fmt_signed(step.ci_high, ts_unit_txt)}]; whole date range). "
                        f"{changepoint_caveat(step)}"
                    ),
                    metric=ts_metric,
                    dimension=None,
                    segment=None,
                    verdict=v_ts,
                    evidence_level="descriptive",
                    p_value=step.p_value,
                    dollar_impact=None,
                    standardized_effect=step.standardized_effect,
                    small_cell=False,
                    adjusted_estimate=None,
                    investigate=StatLabPreset(
                        module="timeseries",
                        params={"metric": ts_metric, "freq": "D", "horizon": 30},
                        filters=filters.model_copy(),
                    ),
                    sql=_to_trace_entries(ts_res.trace),
                )
            )

    # ---- Family 4: association ----
    if "association" in families:
        # 4a. SAVE20 -> net_margin adjusted for tenure_days + tier (T5 flagship)
        reg_res = bi_queries.get_regression_frame(
            queries.conn,
            filters,
            outcome="net_margin",
            predictors=["promo"],
            controls=["tenure_days", "tier"],
            family="ols",
        )
        promo_cand = novacart_promo_association_candidate(
            filters=filters,
            frame=reg_res.frame,
            sql=_to_trace_entries(reg_res.trace),
            alpha=alpha,
            months_in_range=span_months,
        )
        if promo_cand is not None:
            candidates.append(promo_cand)

        # 4b. SAVE20 -> gross_revenue adjusted for tenure_days + tier + is_wholesale
        reg_rev_res = bi_queries.get_regression_frame(
            queries.conn,
            filters,
            outcome="gross_revenue",
            predictors=["promo"],
            controls=["tenure_days", "tier", "is_wholesale"],
            family="ols",
        )
        if len(reg_rev_res.frame) >= 30:
            try:
                comp = naive_vs_adjusted(
                    reg_rev_res.frame,
                    outcome="gross_revenue",
                    treatment=["promo"],
                    controls=["tenure_days", "tier", "is_wholesale"],
                    family="ols",
                    alpha=alpha,
                    unit="usd",
                    clusters=reg_rev_res.frame.get("customer_id"),
                    huber=False,
                )
                adj = comp.treatment
                p_val = max(min(adj.p_value, 1.0), 1e-300)
                se = (adj.ci_high - adj.ci_low) / (2.0 * float(stats.norm.isf(alpha / 2.0)))
                tost_p = (
                    inf.tost_normal(adj.estimate, se, 5.0, alpha=alpha / 2.0).p_value
                    if se > 1e-12
                    else 1.0
                )
                v_res = inf.verdict(
                    adj.estimate, adj.ci_low, adj.ci_high, 5.0, p_val, tost_p, ci_level=1.0 - alpha
                )
                v_obj = Verdict(
                    state=v_res.state,
                    estimate=v_res.estimate,
                    ci_low=v_res.ci_low,
                    ci_high=v_res.ci_high,
                    ci_level=1.0 - alpha,
                    relative_pct=None,
                    unit="usd",
                    threshold=5.0,
                    p_value=p_val,
                    tost_p=tost_p,
                    method="Customer-clustered OLS adjusted for tier, tenure, and wholesale",
                    basis="mean",
                )
                n_promo = int(pd.Series(reg_rev_res.frame["promo"]).astype(bool).sum())
                monthly_promo = n_promo / span_months
                candidates.append(
                    ScanCandidate(
                        id="exp-assoc-promo-gross-revenue",
                        family="association",
                        title=(
                            f"SAVE20 adjusted gross revenue association is "
                            f"{_fmt_signed(adj.estimate, 'usd')}/order"
                        ),
                        summary=(
                            f"Controlling for tier, tenure, and wholesale status, SAVE20 orders "
                            f"averaged {_fmt_signed(adj.estimate, 'usd')} in gross revenue "
                            f"(95% CI [{_fmt_signed(adj.ci_low, 'usd')}, "
                            f"{_fmt_signed(adj.ci_high, 'usd')}])."
                        ),
                        metric="gross_revenue",
                        dimension="promo",
                        segment="SAVE20",
                        verdict=v_obj,
                        evidence_level="adjusted_association",
                        p_value=p_val,
                        dollar_impact=(
                            DollarImpact(
                                per_month=adj.estimate * monthly_promo,
                                ci_low=adj.ci_low * monthly_promo,
                                ci_high=adj.ci_high * monthly_promo,
                            )
                            if monthly_promo > 0
                            else None
                        ),
                        standardized_effect=abs(adj.estimate / se) if se > 1e-12 else 0.0,
                        small_cell=False,
                        adjusted_estimate=None,
                        investigate=StatLabPreset(
                            module="regression",
                            params={
                                "outcome": "gross_revenue",
                                "predictors": ["promo"],
                                "controls": ["tenure_days", "tier", "is_wholesale"],
                                "family": "ols",
                            },
                            filters=filters.model_copy(),
                        ),
                        sql=_to_trace_entries(reg_rev_res.trace),
                    )
                )
            except (InsufficientDataError, ValueError):
                pass

    window_label = (
        window.label if window is not None else f"{d_min.isoformat()} – {d_max.isoformat()}"
    )
    return finalize_explore_response(
        dataset=filters.dataset,
        comparison_window=window_label,
        alpha=alpha,
        min_n=min_n,
        max_findings=body.max_findings,
        candidates=candidates,
        top_sql=top_sql,
    )


def _explore_upload(
    queries: Queries,
    body: ExploreRequest,
    families: set[ExploreFamily],
) -> ExploreResponse:
    """Multi-family BH-FDR scan on an uploaded CSV table."""
    profile = queries.upload
    assert profile is not None
    filters = body.filters
    alpha = float(body.alpha)
    min_n = int(body.min_n)

    top_sql = _to_trace_entries(upload_queries.get_column_counts(queries.conn, profile).trace)
    bounds = _upload_date_bounds(queries, filters)
    window: ResolvedComparisonWindow | None = None
    if bounds is not None:
        if body.comparison_mode is not None or body.comparison_window is not None:
            window = resolve_insights_window(
                body.comparison_mode,
                body.comparison_window,
                bounds[0],
                bounds[1],
                default_mode="qoq",
                allow_half_split_fallback=False,
            )
        else:
            try:
                window = resolve_insights_window(
                    None,
                    None,
                    bounds[0],
                    bounds[1],
                    default_mode="qoq",
                    allow_half_split_fallback=True,
                )
            except InsufficientDataError:
                window = None
    elif body.comparison_mode is not None or body.comparison_window is not None:
        raise InsufficientDataError("this dataset has no date column for a comparison window")

    numeric_cols = profile.numeric
    primary_metric = next((c for c in numeric_cols if c.binary), None) or (
        numeric_cols[0] if numeric_cols else None
    )
    groupable = profile.groupable[:8]
    candidates: list[ScanCandidate] = []

    # 1. rate_mix (requires date column + primary metric + categorical dimensions)
    if (
        "rate_mix" in families
        and window is not None
        and primary_metric is not None
        and profile.date_column is not None
    ):
        for dim_col in groupable[:6]:
            qres = upload_queries.get_period_dimension_agg(
                queries.conn,
                profile,
                filters,
                metric=primary_metric,
                dimension=dim_col,
                prev_start=window.previous_from,
                prev_end=window.previous_to,
                curr_start=window.current_from,
                curr_end=window.current_to,
            )
            frame = qres.frame.copy()
            if primary_metric.binary:
                frame["successes"] = frame["total_val"].round().astype(int)
            cand = analytic_rate_mix_candidate(
                finding_id=f"exp-upload-ratemix-{dim_col.name}",
                dimension=dim_col.name,
                metric=primary_metric.name,
                is_binary=primary_metric.binary,
                unit="pp" if primary_metric.binary else "units",
                threshold=None,
                frame=frame,
                window=window,
                investigate=_window_preset(
                    dataset=filters.dataset,
                    filters=filters,
                    metric=primary_metric.name,
                    window=window,
                    date_col_name=profile.date_column.name,
                ),
                sql=_to_trace_entries(qres.trace),
                alpha=alpha,
            )
            if cand is not None:
                candidates.append(cand)

    # 2. segment_diff (primary metric across every groupable categorical dimension)
    if "segment_diff" in families and primary_metric is not None:
        for dim_col in groupable:
            qres = upload_queries.get_segment_metric_agg(
                queries.conn,
                profile,
                filters,
                metric=primary_metric,
                dimension=dim_col,
            )
            candidates.extend(
                segment_vs_rest_candidates(
                    dataset=filters.dataset,
                    filters=filters,
                    metric=primary_metric.name,
                    is_binary=primary_metric.binary,
                    unit="pp" if primary_metric.binary else "units",
                    dimension=dim_col.name,
                    agg_frame=qres.frame,
                    sql=_to_trace_entries(qres.trace),
                    alpha=alpha,
                    min_n=min_n,
                )
            )

    # 3. changepoint (daily rows + up to 3 numeric columns)
    if "changepoint" in families and profile.date_column is not None and bounds is not None:
        ts_targets: list[tuple[str, Any]] = [("rows", None)] + [
            (c.name, c) for c in numeric_cols[:3]
        ]
        for m_name, m_col in ts_targets:
            qres = upload_queries.get_daily_totals(queries.conn, profile, filters, metric=m_col)
            if qres.frame.empty:
                continue
            vals = (
                qres.frame["n_rows"].to_numpy(dtype=float)
                if m_col is None
                else (
                    qres.frame["total"].to_numpy(dtype=float)
                    / np.maximum(qres.frame["n"].to_numpy(dtype=float), 1.0)
                )
            )
            series = pd.Series(vals, index=pd.DatetimeIndex(qres.frame["date"]))
            try:
                step = analytic_level_shift(series, alpha=alpha)
            except InsufficientDataError:
                continue
            v_res = inf.verdict(
                step.estimate,
                step.ci_low,
                step.ci_high,
                None,
                step.p_value,
                None,
                ci_level=1.0 - alpha,
            )
            v_cp = Verdict(
                state=v_res.state,
                estimate=v_res.estimate,
                ci_low=v_res.ci_low,
                ci_high=v_res.ci_high,
                ci_level=1.0 - alpha,
                relative_pct=step.relative_pct,
                unit="count" if m_col is None else "units",
                threshold=None,
                p_value=step.p_value,
                tost_p=None,
                method=CHANGEPOINT_METHOD,
                basis="mean",
            )
            candidates.append(
                ScanCandidate(
                    id=f"exp-upload-cp-{m_name}",
                    family="changepoint",
                    title=(
                        f"Daily {m_name} shifted {_fmt_signed(step.estimate)} on "
                        f"{step.split_date.isoformat()}"
                    ),
                    summary=(
                        f"Daily {m_name} moved by {_fmt_signed(step.estimate)} from "
                        f"{step.split_date.isoformat()} onward, after allowing for trend "
                        f"(whole date range). {changepoint_caveat(step)}"
                    ),
                    metric=m_name,
                    dimension=None,
                    segment=None,
                    verdict=v_cp,
                    evidence_level="descriptive",
                    p_value=step.p_value,
                    dollar_impact=None,
                    standardized_effect=step.standardized_effect,
                    small_cell=False,
                    adjusted_estimate=None,
                    investigate=StatLabPreset(
                        module="timeseries",
                        params={"metric": m_name, "freq": "D", "horizon": 30},
                        filters=filters.model_copy(),
                    ),
                    sql=_to_trace_entries(qres.trace),
                )
            )

    # 4. association (primary numeric outcome vs up to 5 other numeric columns)
    if "association" in families and primary_metric is not None and len(numeric_cols) >= 2:
        other_nums = [c for c in numeric_cols if c.name != primary_metric.name][:5]
        for pred_col in other_nums:
            qres = upload_queries.get_numeric_pair_frame(
                queries.conn,
                profile,
                filters,
                outcome=primary_metric,
                predictor=pred_col,
            )
            cand = numeric_association_candidate(
                dataset=filters.dataset,
                filters=filters,
                outcome_name=primary_metric.name,
                outcome_binary=primary_metric.binary,
                predictor_name=pred_col.name,
                frame=qres.frame,
                sql=_to_trace_entries(qres.trace),
                alpha=alpha,
            )
            if cand is not None:
                candidates.append(cand)

    return finalize_explore_response(
        dataset=filters.dataset,
        comparison_window=window.label if window is not None else None,
        alpha=alpha,
        min_n=min_n,
        max_findings=body.max_findings,
        candidates=candidates,
        top_sql=top_sql,
    )


@router.post("/api/insights/explore", **_route_options(ExploreResponse))
def explore(body: ExploreRequest, db: Db) -> ExploreResponse:
    """Multi-family dataset-wide BH-FDR scan with small-cell protection and studio handoffs."""
    queries = open_lab(db, body)
    families = set(body.families) if body.families else set(ALL_FAMILIES)
    if queries.upload is None:
        return _explore_novacart(queries, body, families)
    return _explore_upload(queries, body, families)
