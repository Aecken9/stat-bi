"""The four Stat Lab modules, for NovaCart (API.md Wave 2 pin 3) and uploads (Wave 3 pin 3)."""

import datetime as dt
from contextlib import nullcontext
from typing import Any

import pandas as pd
from fastapi import APIRouter

from app.routers.charts import funnel_limits
from app.routers.common import (
    LATENCY_METRIC,
    MODEL_LOCK,
    Db,
    Queries,
    daily_series,
    date_range,
    open_lab,
    with_note,
    with_statistics,
)
from app.schemas import (
    DistributionRequest,
    DistributionResponse,
    Filters,
    HypothesisRequest,
    HypothesisResponse,
    RegressionRequest,
    RegressionResponse,
    TimeseriesRequest,
    TimeseriesResponse,
)
from app.services import InsufficientDataError, bi_queries, profiler, upload_queries
from app.services.blindspots import MIN_N
from app.services.distributions import (
    concentration_payload,
    describe,
    fence_outliers,
    histogram_payload,
    kde_payload,
    qq_payload,
    tail_sensitivity,
    trim_sensitivity,
)
from app.services.hypothesis import compare_two_groups, wilson_ci
from app.services.modeling import ShrinkageResult, eb_beta_binomial_shrink, naive_vs_adjusted
from app.services.profiler import TableProfile
from app.services.timeseries import analyze_timeseries

BINARY_METRIC = "converted"
NO_SESSIONS = "no sessions match these filters"
NO_ROWS = "no rows match these filters"
# Resampled values per continuous upload comparison: large groups get fewer bootstrap draws.
BOOTSTRAP_BUDGET = 200_000_000
BOOTSTRAP_DRAWS, MIN_BOOTSTRAP_DRAWS = 5000, 500
MAX_OUTLIERS = 1000  # an upload's outlier list is cut to the largest values
ADDITIVE_METRICS = ("sessions", "orders", "revenue", "net_margin")  # a quiet day is a true zero
# Ratio metric -> (numerator column, weight column, scale), for summing days into weeks.
WEEKLY_RATIOS = {
    "conversion_pct": ("orders", "sessions", 100.0),
    "aov": ("revenue", "orders", 1.0),
    LATENCY_METRIC: (None, "sessions", 1.0),
}

router = APIRouter()


def _route_options(model: Any) -> dict[str, Any]:
    return {"response_model": model, "response_model_exclude_unset": True}


# --- Hypothesis -----------------------------------------------------------------------------


def _against_pooled(result: ShrinkageResult, alpha: float) -> dict[str, Any]:
    rows = sorted(result.rows, key=lambda r: (-r.raw_pct, r.label))
    intervals = [wilson_ci(r.successes, r.trials, alpha) for r in rows]  # at the request's level
    return {
        "test": "bh_fdr_vs_pooled",
        "reason": (
            "No pair of groups was named, so each group is tested against the pooled rate with an "
            "exact binomial test, adjusted by Benjamini-Hochberg."
        ),
        "pooled_rate_pct": result.pooled_rate_pct,
        "alpha": alpha,
        "n_significant": result.n_significant,
        "groups": [
            {
                "name": r.label,
                "n": r.trials,
                "successes": r.successes,
                "rate_pct": r.raw_pct,
                "ci_low": ci.ci_low_pct,
                "ci_high": ci.ci_high_pct,
                "shrunk_pct": r.shrunk_pct,
                "p_value": r.p_value,
                "q_value": r.q_value,
                "significant": r.significant,
            }
            for r, ci in zip(rows, intervals, strict=True)
        ],
    }


def _novacart_samples(queries: Queries, body: HypothesisRequest) -> pd.DataFrame:
    if body.group_by == "promo" and bi_queries.HYPOTHESIS_METRICS.get(body.metric) == "session":
        raise ValueError("group_by 'promo' is only valid for per-order metrics")
    if body.groups is None and body.metric != BINARY_METRIC:
        raise ValueError("omitting groups requires the binary metric 'converted'")
    return queries.run(
        bi_queries.get_hypothesis_frame,
        body.filters,
        metric=body.metric,
        group_by=body.group_by,
        groups=body.groups,
    )


def _upload_samples(
    queries: Queries, profile: TableProfile, body: HypothesisRequest
) -> pd.DataFrame:
    metric = profiler.numeric_metric(profile, body.metric)
    group, part = profiler.group_spec(profile, body.group_by)
    if body.groups is None and not metric.binary:
        raise ValueError(f"omitting groups requires a 0/1 metric; {metric.name!r} is not one")
    return queries.run(
        upload_queries.get_hypothesis_frame,
        profile,
        body.filters,
        metric=metric,
        group=group,
        part=part,
        groups=body.groups,
    )


@router.post("/api/statlab/hypothesis", **_route_options(HypothesisResponse))
def statlab_hypothesis(body: HypothesisRequest, db: Db) -> Any:
    queries = open_lab(db, body)
    if body.groups is not None and body.groups[0] == body.groups[1]:
        raise ValueError("the two groups must differ")
    if queries.upload is None:
        frame = _novacart_samples(queries, body)
    else:
        frame = _upload_samples(queries, queries.upload, body)
    if body.groups is None:
        if frame.empty:
            raise InsufficientDataError("no observations match these filters")
        counts = frame.groupby("group", sort=True)["value"].agg(["sum", "size"])
        shrunk = eb_beta_binomial_shrink(
            counts["sum"].to_numpy(),
            counts["size"].to_numpy(),
            labels=[str(name) for name in counts.index],
            fdr_q=body.alpha,
        )
        result = _against_pooled(shrunk, body.alpha)
        charts = {"funnel": funnel_limits(shrunk.funnel)}
        interpretation = shrunk.interpretation
    else:
        samples = [frame.loc[frame["group"] == name, "value"] for name in body.groups]
        if min(len(s) for s in samples) < MIN_N:
            sizes = " and ".join(
                f"{name!r} has {len(s)}" for name, s in zip(body.groups, samples, strict=True)
            )
            raise InsufficientDataError(f"each group needs at least {MIN_N} observations; {sizes}")
        draws = BOOTSTRAP_DRAWS
        # An upload can be far larger than NovaCart; 0/1 data resample cheaply as counts.
        if queries.upload is not None and not all(s.isin((0, 1)).all() for s in samples):
            size = sum(len(s) for s in samples)
            draws = min(draws, max(MIN_BOOTSTRAP_DRAWS, BOOTSTRAP_BUDGET // size))
        comparison = compare_two_groups(
            samples[0].to_numpy(),
            samples[1].to_numpy(),
            names=(body.groups[0], body.groups[1]),
            alpha=body.alpha,
            n_boot=draws,
            unit=_unit(queries, body.metric),
        )
        result, charts = comparison.as_api_result(), comparison.as_api_charts()
        interpretation = comparison.interpretation
        if draws < BOOTSTRAP_DRAWS:
            interpretation = with_note(
                interpretation, f"The bootstrap uses {draws:,} resamples because of the size."
            )
    return {
        "result": result,
        "interpretation": interpretation,
        "charts": charts,
        "sql": queries.sql,
    }


def _unit(queries: Queries, metric: str) -> str | None:
    """The unit prose writes a metric with. An upload's columns carry none we could know."""
    return None if queries.upload is not None else bi_queries.METRIC_UNITS.get(metric)


# --- Regression -----------------------------------------------------------------------------


@router.post("/api/statlab/regression", **_route_options(RegressionResponse))
def statlab_regression(body: RegressionRequest, db: Db) -> Any:
    queries = open_lab(db, body)
    origins: dict[str, float] = {}
    if queries.upload is None:
        frame = queries.run(
            bi_queries.get_regression_frame,
            body.filters,
            outcome=body.outcome,
            predictors=body.predictors,
            controls=body.controls,
            family=body.family,
        )
    else:
        outcome, inputs = profiler.regression_terms(
            queries.upload, body.outcome, body.predictors, body.controls, body.family
        )
        frame = queries.run(
            upload_queries.get_regression_frame,
            queries.upload,
            body.filters,
            columns=[outcome, *inputs],
        )
        profiler.check_regression_frame(frame, [outcome, *inputs])
        frame, origins = profiler.condition_inputs(frame, [outcome, *inputs])
    # The lock guards the logit fit's warning capture; a large upload's OLS must not hold it.
    unguarded = queries.upload is not None and body.family == "ols"
    with nullcontext() if unguarded else MODEL_LOCK:
        models = naive_vs_adjusted(
            frame,
            body.outcome,
            body.predictors,
            body.controls,
            body.family,
            unit=_unit(queries, body.outcome),
            names=None if queries.upload is not None else bi_queries.PROSE_NAMES,
        )
    # The engine learns of separation from a warning, which a concurrent request can swallow.
    if body.family == "logit":
        if max(models.naive_fit.auc, models.fit.auc) >= profiler.SEPARATED_AUC:
            raise InsufficientDataError(
                "the logistic model did not converge; a predictor probably separates the outcome"
            )
    promo_share = {}  # a NovaCart chart; uploads have no promo or tier
    if queries.upload is None:
        shares = queries.run(bi_queries.get_promo_share_by_tier, body.filters)
        promo_share = {str(r.tier): float(r.promo_share_pct) for r in shares.itertuples()}
    term = models.primary_term
    naive = next(c for c in models.naive if c.term == term)
    adjusted = next(c for c in models.adjusted if c.term == term)
    interpretation = models.interpretation
    if origins:
        interpretation = with_note(interpretation, profiler.origin_note(origins))
    return {
        "naive": models.naive,
        "adjusted": models.adjusted,
        "fit": models.fit,
        "vif": models.vif,
        "interpretation": with_statistics(
            interpretation,
            **{f"naive_{term}": naive.estimate, f"adjusted_{term}": adjusted.estimate},
        ),
        "charts": {
            "promo_share_pct_by_tier": promo_share,
            "residuals": {"fitted": models.residuals.fitted, "resid": models.residuals.resid},
        },
        "sql": queries.sql,
    }


# --- Time series ----------------------------------------------------------------------------

LATENCY_VIEW_COLUMNS: dict[str, str] = {
    "mean": "avg_checkout_latency_ms",
    "p75": "p75_checkout_latency_ms",
    "p95": "p95_checkout_latency_ms",
}
LATENCY_QUANTILES: dict[str, float] = {"p75": 0.75, "p95": 0.95}


def _latency_percentile_daily(
    conn: Any, filters: Filters, statistic: str
) -> bi_queries.QueryResult:
    """Daily p75 or p95 checkout latency from `vw_mobile_latency_daily` (or `vw_sessions`)."""
    col = LATENCY_VIEW_COLUMNS[statistic]
    quantile = LATENCY_QUANTILES[statistic]
    single_device_only = (
        not filters.channels
        and not filters.regions
        and not filters.tiers
        and bool(filters.devices)
        and len(filters.devices) == 1
    )
    if single_device_only:
        conds: list[str] = ["device = ?"]
        params: list[Any] = [filters.devices[0]]
        if filters.date_from is not None:
            conds.append("date >= CAST(? AS DATE)")
            params.append(filters.date_from.isoformat())
        if filters.date_to is not None:
            conds.append("date <= CAST(? AS DATE)")
            params.append(filters.date_to.isoformat())
        where_sql = f"WHERE {' AND '.join(conds)}"
        sql = f"""
SELECT
    date,
    {col} AS value
FROM vw_mobile_latency_daily
{where_sql}
ORDER BY date
""".strip()
        label = f"Daily checkout_latency_ms ({statistic})"
    else:
        where_sql, params = bi_queries.build_filter_clause(filters)
        sql = f"""
SELECT
    date,
    QUANTILE_CONT(CAST(checkout_latency_ms AS DOUBLE), {quantile}) AS value
FROM vw_sessions
{where_sql}
GROUP BY date
ORDER BY date
""".strip()
        label = f"Daily checkout_latency_ms ({statistic}, filtered)"
    frame = conn.execute(sql, params).df()
    return bi_queries.QueryResult(
        frame=frame,
        trace=[{"label": label, "sql": sql, "params": params}],
    )


def _latency_percentile_weekly(
    conn: Any,
    filters: Filters,
    statistic: str,
    first_monday: dt.date,
    last_sunday: dt.date,
) -> bi_queries.QueryResult:
    """True weekly p75 or p95 checkout latency across all sessions in each Mon-Sun week."""
    quantile = LATENCY_QUANTILES[statistic]
    where_sql, params = bi_queries.build_filter_clause(
        filters,
        extra_conditions=["date >= CAST(? AS DATE)", "date <= CAST(? AS DATE)"],
        extra_params=[first_monday.isoformat(), last_sunday.isoformat()],
    )
    sql = f"""
SELECT
    CAST(date_trunc('week', date) AS DATE) AS date,
    QUANTILE_CONT(CAST(checkout_latency_ms AS DOUBLE), {quantile}) AS value
FROM vw_sessions
{where_sql}
GROUP BY CAST(date_trunc('week', date) AS DATE)
ORDER BY date
""".strip()
    frame = conn.execute(sql, params).df()
    return bi_queries.QueryResult(
        frame=frame,
        trace=[
            {
                "label": f"Weekly checkout_latency_ms ({statistic})",
                "sql": sql,
                "params": params,
            }
        ],
    )


def _weekly(
    queries: Queries,
    filters: Filters,
    metric: str,
    start: dt.date,
    end: dt.date,
    statistic: str | None = None,
) -> pd.Series:
    """Daily rows summed into whole Monday-to-Sunday weeks; ratios are re-derived from sums."""
    days = profiler.whole_weeks(start, end)
    if metric == LATENCY_METRIC and statistic in LATENCY_QUANTILES:
        frame = queries.run(
            _latency_percentile_weekly,
            filters,
            statistic,
            days[0].date(),
            days[-1].date(),
        )
        if frame.empty:
            raise InsufficientDataError(NO_SESSIONS)
        weeks = pd.date_range(days[0], days[-1], freq="7D")
        return pd.Series(
            frame["value"].to_numpy(dtype=float), index=pd.DatetimeIndex(frame["date"])
        ).reindex(weeks)

    def daily(name: str) -> pd.Series:
        frame = queries.run(bi_queries.get_daily_series, filters, metric=name)
        if frame.empty:
            raise InsufficientDataError(NO_SESSIONS)
        return daily_series(frame, start, end, 0.0)

    def total(series: pd.Series) -> pd.Series:
        return series.reindex(days).resample("7D", origin="start").sum()

    if metric in ADDITIVE_METRICS:
        return total(daily(metric))
    numerator, weight, scale = WEEKLY_RATIOS[metric]
    weights = daily(weight)
    parts = daily(numerator) if numerator else daily(metric) * weights
    totals = total(weights)
    return scale * total(parts) / totals.where(totals > 0)


def series_for(
    queries: Queries,
    filters: Filters,
    metric: str,
    freq: str,
    statistic: str | None = None,
) -> pd.Series:
    """One value per day or complete week over the filtered range, true zeros filled in."""
    if metric not in bi_queries.TIMESERIES_METRICS:
        raise ValueError(f"unknown time-series metric {metric!r}")
    start, end = date_range(queries, filters)
    if freq == "W":
        return _weekly(queries, filters, metric, start, end, statistic=statistic)
    if metric == LATENCY_METRIC and statistic in LATENCY_QUANTILES:
        frame = queries.run(_latency_percentile_daily, filters, statistic)
    else:
        frame = queries.run(bi_queries.get_daily_series, filters, metric=metric)
    if frame.empty:
        raise InsufficientDataError(NO_SESSIONS)
    return daily_series(frame, start, end, 0.0 if metric in ADDITIVE_METRICS else None)


def upload_series(
    queries: Queries, profile: TableProfile, filters: Filters, metric: str, freq: str
) -> pd.Series:
    """Rows, or a column's mean, per day or complete week inside the filtered date range."""
    column = profiler.timeseries_metric(profile, metric)
    bounds = queries.run(upload_queries.get_date_bounds, profile).iloc[0]
    start, end = (upload_queries.as_day(bounds[key]) for key in ("date_min", "date_max"))
    if start is None or end is None:
        raise InsufficientDataError("the date column holds no dates")
    start = max(start, filters.date_from or start)
    end = min(end, filters.date_to or end)
    if start > end:
        raise InsufficientDataError(NO_ROWS)
    daily = queries.run(upload_queries.get_daily_totals, profile, filters, metric=column)
    if daily.empty:
        raise InsufficientDataError(NO_ROWS)
    return profiler.period_series(daily, start, end, counting=column is None, freq=freq)


@router.post("/api/statlab/timeseries", **_route_options(TimeseriesResponse))
def statlab_timeseries(body: TimeseriesRequest, db: Db) -> Any:
    queries = open_lab(db, body)
    if body.statistic is not None and (queries.upload is not None or body.metric != LATENCY_METRIC):
        raise ValueError("statistic is only supported for checkout_latency_ms")
    statistic = (
        body.statistic or "mean"
        if queries.upload is None and body.metric == LATENCY_METRIC
        else None
    )
    if queries.upload is None:
        series = series_for(queries, body.filters, body.metric, body.freq, statistic=statistic)
    else:
        series = upload_series(queries, queries.upload, body.filters, body.metric, body.freq)
    with MODEL_LOCK:
        analysis = analyze_timeseries(
            series,
            body.freq,
            body.horizon,
            unit=_unit(queries, body.metric),
            metric=body.metric if queries.upload is None else None,
        )
    interpretation = analysis.interpretation
    if queries.upload is not None:
        column = profiler.timeseries_metric(queries.upload, body.metric)
        if column is not None:
            interpretation = with_note(
                interpretation, f"Each period is the mean of {column.name} over its rows."
            )
    elif body.metric == LATENCY_METRIC:
        interpretation = with_statistics(
            interpretation, shift_ms=interpretation.details.statistics.get("shift")
        )
        if statistic in LATENCY_QUANTILES:
            pct_label = "75th" if statistic == "p75" else "95th"
            interpretation = with_note(
                interpretation,
                f"Each period summarizes the {pct_label} percentile ({statistic}) "
                "checkout latency.",
            )
    return {
        "stl": analysis.stl,
        "changepoints": analysis.changepoints,
        "forecast": analysis.forecast,
        "interpretation": interpretation,
        "sql": queries.sql,
        "statistic": statistic,
        "level_shift": analysis.level_shift,
        "cusum_p": analysis.cusum_p,
        "variance_change": analysis.variance_change,
        "backtest": analysis.backtest,
        "forecast_fit_from": analysis.forecast_fit_from,
        "forecast_caveats": analysis.forecast_caveats,
    }


# --- Distribution ---------------------------------------------------------------------------


def _distribution_segment_frame(
    conn: Any, filters: Filters, *, metric: str, segment: str
) -> bi_queries.QueryResult:
    """Distribution `(id, value)` rows for a NovaCart segment (`retail` or `wholesale`)."""
    if metric not in bi_queries.DISTRIBUTION_METRICS:
        raise ValueError(
            f"Unsupported distribution metric {metric!r}; "
            f"allowed: {', '.join(bi_queries.DISTRIBUTION_METRICS)}"
        )
    grain = bi_queries.DISTRIBUTION_METRICS[metric]
    col_sql = bi_queries._DISTRIBUTION_COL_SQL[metric]
    id_col = "order_id" if grain == "order" else "session_id"
    extra_conds = (
        ["order_id IS NOT NULL", "is_wholesale = ?"]
        if grain == "order"
        else ["is_wholesale = ?"]
    )
    where_sql, params = bi_queries.build_filter_clause(
        filters,
        extra_conditions=extra_conds,
        extra_params=[segment == "wholesale"],
    )
    sql = (
        f"SELECT\n"
        f"    {id_col} AS id,\n"
        f"    {col_sql} AS value\n"
        f"FROM vw_sessions\n"
        f"{where_sql}\n"
        f"ORDER BY {id_col}"
    )
    frame = conn.execute(sql, params).df()
    return bi_queries.QueryResult(
        frame=frame,
        trace=[
            {
                "label": f"Distribution values: {metric} ({segment})",
                "sql": sql,
                "params": params,
            }
        ],
    )


@router.post("/api/statlab/distribution", **_route_options(DistributionResponse))
def statlab_distribution(body: DistributionRequest, db: Db) -> Any:
    queries = open_lab(db, body)
    segment = body.segment or "all"
    if queries.upload is not None and segment != "all":
        raise ValueError("segment filtering is only supported on the NovaCart dataset")
    if queries.upload is None:
        if segment == "all":
            frame = queries.run(bi_queries.get_distribution_frame, body.filters, metric=body.metric)
        else:
            frame = queries.run(
                _distribution_segment_frame, body.filters, metric=body.metric, segment=segment
            )
    else:
        column = profiler.numeric_metric(queries.upload, body.metric)
        frame = queries.run(
            upload_queries.get_distribution_frame, queries.upload, body.filters, metric=column
        )
    if frame.empty:
        raise InsufficientDataError("no observations match these filters")
    ids = frame["id"].to_numpy()
    if queries.upload is not None:
        profiler.check_spread(frame["value"], body.metric)
        ids = profiler.safe_ids(frame["id"])
    values = frame["value"].to_numpy(dtype=float)
    unit = _unit(queries, body.metric)
    qq_kind = body.qq or ("lognormal" if unit == "usd" and bool((values > 0).all()) else "normal")
    description = describe(values, body.trim_pct, unit=unit)
    histogram = histogram_payload(values, unit=unit)
    kde = kde_payload(values)
    qq = qq_payload(values, kind=qq_kind)
    outliers = fence_outliers(values, ids, unit=unit)
    tail = tail_sensitivity(values, unit=unit)
    conc = concentration_payload(values)
    listed = outliers.outliers
    stats_extra: dict[str, float | None] = {
        "iqr_fence": outliers.iqr_upper_fence,
        "upper_fence": outliers.upper_fence,
        "medcouple": outliers.medcouple,
        "n_outliers": len(outliers.outliers),
        "n_medcouple_outliers": outliers.n_medcouple,
        "n_iqr_outliers": outliers.n_iqr,
        "n_log_iqr_outliers": outliers.n_log_iqr,
        "n_clipped_qq": len(qq.clipped_points),
    }
    if conc is not None:
        stats_extra.update(
            {
                "top_0_1_pct_share": conc.concentration.top_0_1_pct_share,
                "top_1_pct_share": conc.concentration.top_1_pct_share,
                "top_0_1_pct_rows": conc.top_0_1_pct_rows,
                "top_1_pct_rows": conc.top_1_pct_rows,
                "gini": conc.gini,
            }
        )
    interpretation = with_statistics(description.interpretation, **stats_extra)
    fence_note = (
        f"Fences ({outliers.method}): {outliers.n_medcouple:,} flagged by medcouple vs. "
        f"{outliers.n_iqr:,} by classic 1.5xIQR"
        + (
            f" ({outliers.n_log_iqr:,} by log-IQR)."
            if outliers.n_log_iqr is not None
            else "."
        )
    )
    interpretation = with_note(interpretation, fence_note)
    if qq.clipped_points:
        interpretation = with_note(
            interpretation,
            f"Q-Q plot ({qq.kind}): {len(qq.clipped_points):,} extreme point(s) lie outside "
            "the drawn linear range and are annotated separately.",
        )
    if queries.upload is not None and len(listed) > MAX_OUTLIERS:
        interpretation = with_note(
            interpretation, f"Of {len(listed):,} outliers the {MAX_OUTLIERS:,} largest are listed."
        )
        listed = listed[:MAX_OUTLIERS]
    return {
        "summary": description.summary,
        "histogram": {"bin_edges": histogram.bin_edges, "counts": histogram.counts},
        "kde": {"x": kde.x, "density": kde.density},
        "qq": {"theoretical": qq.theoretical, "sample": qq.sample},
        "outliers": listed,
        "sensitivity": trim_sensitivity(values, unit=unit).points,
        "interpretation": interpretation,
        "sql": queries.sql,
        "segment": segment,
        "qq_kind": qq.kind,
        "fence_method": outliers.method,
        "clipped_points": qq.clipped_points,
        "concentration": conc.concentration if conc is not None else None,
        "lorenz": conc.lorenz if conc is not None else None,
        "tail_sensitivity": tail.points,
    }
