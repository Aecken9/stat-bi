"""Event Impact studio: difference-in-differences for a dated event (API.md Wave 6 pin 3)."""

import datetime as dt
from dataclasses import replace
from typing import Any

import pandas as pd
from fastapi import APIRouter

from app.db.database import NOVACART_DATASET
from app.routers.common import Db, Queries, open_lab
from app.schemas import EventImpactRequest, EventImpactResponse, Filters
from app.services import InsufficientDataError, bi_queries, did, profiler, upload_queries

router = APIRouter()

# metric -> (spec with its default threshold, cell kind, scale)
_NOVACART: dict[str, tuple[did.MetricSpec, did.Kind, float]] = {
    "checkout_latency_ms": (
        did.MetricSpec("checkout_latency_ms", "checkout latency", "ms", "mean", 25.0),
        "mean",
        1.0,
    ),
    "converted": (did.MetricSpec("converted", "conversion rate", "pp", "rate", 0.5), "mean", 100.0),
    "gross_revenue": (
        did.MetricSpec("gross_revenue", "order value", "usd", "mean", 5.0),
        "mean",
        1.0,
    ),
    "net_margin": (
        did.MetricSpec("net_margin", "net margin per order", "usd", "mean", 5.0),
        "mean",
        1.0,
    ),
    "sessions": (
        did.MetricSpec("sessions", "sessions per day", "count", "per_day", None),
        "per_day",
        1.0,
    ),
    "orders": (
        did.MetricSpec("orders", "orders per day", "count", "per_day", None),
        "per_day",
        1.0,
    ),
}


def _counts(daily: pd.DataFrame, event_date: dt.date) -> dict[str, int]:
    """Rows behind each arm before and after the event (`n` summed over the window)."""
    days = pd.to_datetime(daily["date"])
    post = days >= pd.Timestamp(event_date)
    counts = {}
    for arm in ("treated", "control"):
        mine = daily["arm"] == arm
        counts[f"n_{arm}_pre"] = int(daily.loc[mine & ~post, "n"].sum())
        counts[f"n_{arm}_post"] = int(daily.loc[mine & post, "n"].sum())
    return counts


def _date_note(filters: Filters, start: dt.date, end: dt.date) -> list[tuple[str, bool, str]]:
    if filters.date_from is None and filters.date_to is None:
        return []
    return [
        (
            "Study window replaces the global date range",
            True,
            f"The event window {start.isoformat()} to {end.isoformat()} is used in place of the "
            "global date filter, so the pre- and post-event weeks are always complete.",
        )
    ]


def _analyse(
    body: EventImpactRequest,
    daily: pd.DataFrame,
    spec: did.MetricSpec,
    kind: did.Kind,
    scale: float,
    span: tuple[dt.date, dt.date],
    *,
    extra: list[tuple[str, bool, str]],
    sql: list[dict[str, Any]],
    dollar_for: Any = None,
) -> dict[str, Any]:
    window = dict(
        event_date=body.event_date, pre_weeks=body.pre_weeks, post_weeks=body.post_weeks,
        kind=kind, span=span, scale=scale,
    )  # fmt: skip
    arms = set(daily["arm"])
    if not {"treated", "control"} <= arms:
        missing = body.treated if "treated" not in arms else body.control
        raise InsufficientDataError(
            f"No rows for {body.segment_by} = {missing!r} in the event window"
        )
    cells = did.weekly_cells(daily, **window)
    estimate = did.estimate_did(cells, alpha=body.alpha)
    dollar = dollar_for(estimate) if dollar_for is not None else None
    points = did.daily_points(daily, **window) if body.freq == "D" else None
    return did.build_response(
        estimate, cells, spec, event_date=body.event_date, segment_by=body.segment_by,
        treated=body.treated, control=body.control, pre_weeks=body.pre_weeks,
        post_weeks=body.post_weeks, freq=body.freq, counts=_counts(daily, body.event_date),
        dollar=dollar, extra_assumptions=extra, daily=points, sql=sql,
    )  # fmt: skip


def _novacart(body: EventImpactRequest, queries: Queries) -> dict[str, Any]:
    if body.metric not in _NOVACART:
        raise ValueError(
            f"Unsupported Event Impact metric {body.metric!r}; allowed: {', '.join(_NOVACART)}"
        )
    if body.segment_by not in bi_queries.EVENT_IMPACT_SEGMENTS:
        raise ValueError(
            f"Unsupported segment_by {body.segment_by!r}; allowed: "
            f"{', '.join(bi_queries.EVENT_IMPACT_SEGMENTS)}"
        )
    spec, kind, scale = _NOVACART[body.metric]
    threshold = body.threshold if body.threshold is not None else spec.threshold
    spec = replace(spec, threshold=threshold)
    span = queries.bounds()
    start, end = did.window_bounds(body.event_date, body.pre_weeks, body.post_weeks)

    field = bi_queries.EVENT_IMPACT_SEGMENTS[body.segment_by]
    dropped = getattr(body.filters, field)
    filters = body.filters.model_copy(update={field: None, "date_from": None, "date_to": None})
    label = f"{body.treated} vs {body.control} {body.metric} by day around {body.event_date}"
    extra = _date_note(body.filters, start, end)
    if dropped:
        listed = ", ".join(dropped)
        label += f" (global {field} filter [{listed}] dropped so both arms are fetched)"
        extra.append(
            (
                f"Global {body.segment_by} filter dropped",
                True,
                f"The global {field} filter ({listed}) was dropped so that both the treated arm "
                f"({body.treated}) and the control arm ({body.control}) are fetched; every other "
                "global filter still applies to both arms.",
            )
        )
    daily = queries.run(
        bi_queries.get_event_impact_daily, filters, metric=body.metric,
        segment_by=body.segment_by, treated=body.treated, control=body.control,
        date_from=start, date_to=end, label=label,
    )  # fmt: skip

    def dollar_for(estimate: did.DidEstimate) -> dict[str, float] | None:
        if body.metric not in ("converted", "gross_revenue", "net_margin"):
            return None
        post_end = min(end, span[1])
        post_days = (post_end - max(body.event_date, span[0])).days + 1
        if post_days <= 0:
            return None
        volume = queries.run(
            bi_queries.get_event_impact_volume, filters, segment_by=body.segment_by,
            treated=body.treated, date_from=body.event_date, date_to=post_end,
        ).iloc[0]  # fmt: skip
        if body.metric == "converted":
            orders = float(volume["orders"])
            aov = float(volume["revenue"]) / orders if orders > 0 else float("nan")
            return did.monthly_dollar_impact(
                estimate, volume_per_day=float(volume["sessions"]) / post_days,
                value_per_unit=aov, rate_pp=True,
            )  # fmt: skip
        return did.monthly_dollar_impact(
            estimate, volume_per_day=float(volume["orders"]) / post_days, value_per_unit=1.0,
            rate_pp=False,
        )  # fmt: skip

    return _analyse(
        body, daily, spec, kind, scale, span, extra=extra, sql=queries.sql, dollar_for=dollar_for
    )


def _upload(body: EventImpactRequest, queries: Queries) -> dict[str, Any]:
    profile = queries.upload
    assert profile is not None
    if profile.date_column is None:
        raise ValueError("Event Impact needs a date column; this dataset has none")
    segment = next((c for c in profile.groupable if c.name == body.segment_by), None)
    if segment is None:
        raise ValueError(
            f"unknown segment_by {body.segment_by!r}: use a categorical column with "
            f"{profiler.GROUP_VALUES[0]} to {profiler.GROUP_VALUES[1]} values"
        )
    metrics = profiler.timeseries_metrics(profile)
    if body.metric not in metrics:
        raise ValueError(f"unknown metric {body.metric!r} for this dataset")
    column = metrics[body.metric]
    if column is None:
        spec = did.MetricSpec(body.metric, "rows per day", "count", "per_day", body.threshold)
        kind, scale = "per_day", 1.0
    elif column.binary:
        spec = did.MetricSpec(body.metric, f"{body.metric} rate", "pp", "rate", body.threshold)
        kind, scale = "mean", 100.0
    else:
        spec = did.MetricSpec(body.metric, body.metric, "units", "mean", body.threshold)
        kind, scale = "mean", 1.0
    bounds = queries.run(upload_queries.get_date_bounds, profile).iloc[0]
    first, last = (
        upload_queries.as_day(bounds["date_min"]),
        upload_queries.as_day(bounds["date_max"]),
    )
    if first is None or last is None:
        raise InsufficientDataError("the date column holds no dates")
    start, end = did.window_bounds(body.event_date, body.pre_weeks, body.post_weeks)
    daily = queries.run(
        upload_queries.get_event_impact_daily, profile, metric=column, segment=segment,
        treated=body.treated, control=body.control, date_from=start, date_to=end,
    )  # fmt: skip
    extra = _date_note(body.filters, start, end)
    return _analyse(body, daily, spec, kind, scale, (first, last), extra=extra, sql=queries.sql)


@router.post(
    "/api/statlab/event-impact",
    response_model=EventImpactResponse,
    response_model_exclude_unset=True,
)
def event_impact(body: EventImpactRequest, db: Db) -> Any:
    if body.treated == body.control:
        raise ValueError("treated and control segments must be different")
    queries = open_lab(db, body)
    if body.filters.dataset == NOVACART_DATASET:
        payload = _novacart(body, queries)
    else:
        payload = _upload(body, queries)
    return EventImpactResponse.model_validate(payload)
