"""The four Stat Lab modules (API.md "Stat Lab vocabulary")."""

import datetime as dt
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
    open_queries,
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
from app.services import InsufficientDataError, bi_queries
from app.services.blindspots import MIN_N
from app.services.distributions import (
    describe,
    histogram_payload,
    iqr_outliers,
    kde_payload,
    qq_payload,
    trim_sensitivity,
)
from app.services.hypothesis import compare_two_groups, wilson_ci
from app.services.modeling import ShrinkageResult, eb_beta_binomial_shrink, naive_vs_adjusted
from app.services.timeseries import analyze_timeseries

BINARY_METRIC = "converted"
NO_SESSIONS = "no sessions match these filters"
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


@router.post("/api/statlab/hypothesis", **_route_options(HypothesisResponse))
def statlab_hypothesis(body: HypothesisRequest, db: Db) -> Any:
    queries = open_queries(db, body)
    if body.group_by == "promo" and bi_queries.HYPOTHESIS_METRICS.get(body.metric) == "session":
        raise ValueError("group_by 'promo' is only valid for per-order metrics")
    if body.groups is not None and body.groups[0] == body.groups[1]:
        raise ValueError("the two groups must differ")
    if body.groups is None and body.metric != BINARY_METRIC:
        raise ValueError("omitting groups requires the binary metric 'converted'")
    frame = queries.run(
        bi_queries.get_hypothesis_frame,
        body.filters,
        metric=body.metric,
        group_by=body.group_by,
        groups=body.groups,
    )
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
        comparison = compare_two_groups(
            samples[0].to_numpy(),
            samples[1].to_numpy(),
            names=(body.groups[0], body.groups[1]),
            alpha=body.alpha,
        )
        result, charts = comparison.as_api_result(), comparison.as_api_charts()
        interpretation = comparison.interpretation
    return {
        "result": result,
        "interpretation": interpretation,
        "charts": charts,
        "sql": queries.sql,
    }


# --- Regression -----------------------------------------------------------------------------


@router.post("/api/statlab/regression", **_route_options(RegressionResponse))
def statlab_regression(body: RegressionRequest, db: Db) -> Any:
    queries = open_queries(db, body)
    frame = queries.run(
        bi_queries.get_regression_frame,
        body.filters,
        outcome=body.outcome,
        predictors=body.predictors,
        controls=body.controls,
        family=body.family,
    )
    with MODEL_LOCK:
        models = naive_vs_adjusted(frame, body.outcome, body.predictors, body.controls, body.family)
    shares = queries.run(bi_queries.get_promo_share_by_tier, body.filters)
    term = models.primary_term
    naive = next(c for c in models.naive if c.term == term)
    adjusted = next(c for c in models.adjusted if c.term == term)
    return {
        "naive": models.naive,
        "adjusted": models.adjusted,
        "fit": models.fit,
        "vif": models.vif,
        "interpretation": with_statistics(
            models.interpretation,
            **{f"naive_{term}": naive.estimate, f"adjusted_{term}": adjusted.estimate},
        ),
        "charts": {
            "promo_share_pct_by_tier": {
                str(r.tier): float(r.promo_share_pct) for r in shares.itertuples()
            },
            "residuals": {"fitted": models.residuals.fitted, "resid": models.residuals.resid},
        },
        "sql": queries.sql,
    }


# --- Time series ----------------------------------------------------------------------------


def _weekly(
    queries: Queries, filters: Filters, metric: str, start: dt.date, end: dt.date
) -> pd.Series:
    """Daily rows summed into whole Monday-to-Sunday weeks; ratios are re-derived from sums."""

    def daily(name: str) -> pd.Series:
        frame = queries.run(bi_queries.get_daily_series, filters, metric=name)
        if frame.empty:
            raise InsufficientDataError(NO_SESSIONS)
        return daily_series(frame, start, end, 0.0)

    first = start + dt.timedelta(days=(7 - start.weekday()) % 7)
    weeks = (end - first).days // 7 + 1 if end >= first else 0
    if weeks > 0 and first + dt.timedelta(days=7 * weeks - 1) > end:
        weeks -= 1
    if weeks < 1:
        raise InsufficientDataError("the date range holds no complete week")
    days = pd.date_range(first, periods=7 * weeks)

    def total(series: pd.Series) -> pd.Series:
        return series.reindex(days).resample("7D", origin="start").sum()

    if metric in ADDITIVE_METRICS:
        return total(daily(metric))
    numerator, weight, scale = WEEKLY_RATIOS[metric]
    weights = daily(weight)
    parts = daily(numerator) if numerator else daily(metric) * weights
    totals = total(weights)
    return scale * total(parts) / totals.where(totals > 0)


def series_for(queries: Queries, filters: Filters, metric: str, freq: str) -> pd.Series:
    """One value per day or complete week over the filtered range, true zeros filled in."""
    if metric not in bi_queries.TIMESERIES_METRICS:
        raise ValueError(f"unknown time-series metric {metric!r}")
    start, end = date_range(queries, filters)
    if freq == "W":
        return _weekly(queries, filters, metric, start, end)
    frame = queries.run(bi_queries.get_daily_series, filters, metric=metric)
    if frame.empty:
        raise InsufficientDataError(NO_SESSIONS)
    return daily_series(frame, start, end, 0.0 if metric in ADDITIVE_METRICS else None)


@router.post("/api/statlab/timeseries", **_route_options(TimeseriesResponse))
def statlab_timeseries(body: TimeseriesRequest, db: Db) -> Any:
    queries = open_queries(db, body)
    series = series_for(queries, body.filters, body.metric, body.freq)
    with MODEL_LOCK:
        analysis = analyze_timeseries(series, body.freq, body.horizon)
    interpretation = analysis.interpretation
    if body.metric == LATENCY_METRIC:
        interpretation = with_statistics(
            interpretation, shift_ms=interpretation.details.statistics.get("shift")
        )
    return {
        "stl": analysis.stl,
        "changepoints": analysis.changepoints,
        "forecast": analysis.forecast,
        "interpretation": interpretation,
        "sql": queries.sql,
    }


# --- Distribution ---------------------------------------------------------------------------


@router.post("/api/statlab/distribution", **_route_options(DistributionResponse))
def statlab_distribution(body: DistributionRequest, db: Db) -> Any:
    queries = open_queries(db, body)
    frame = queries.run(bi_queries.get_distribution_frame, body.filters, metric=body.metric)
    if frame.empty:
        raise InsufficientDataError("no observations match these filters")
    values = frame["value"].to_numpy(dtype=float)
    description = describe(values, body.trim_pct)
    histogram, kde, qq = histogram_payload(values), kde_payload(values), qq_payload(values)
    outliers = iqr_outliers(values, frame["id"].to_numpy())
    return {
        "summary": description.summary,
        "histogram": {"bin_edges": histogram.bin_edges, "counts": histogram.counts},
        "kde": {"x": kde.x, "density": kde.density},
        "qq": {"theoretical": qq.theoretical, "sample": qq.sample},
        "outliers": outliers.outliers,
        "sensitivity": trim_sensitivity(values).points,
        "interpretation": with_statistics(
            description.interpretation, iqr_fence=outliers.upper_fence
        ),
        "sql": queries.sql,
    }
