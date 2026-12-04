"""Blindspot rules: the statistical traps a traditional dashboard walks into.

Pure functions: frames from `services.bi_queries` in, dicts matching `app.schemas.Blindspot` out.
Each rule returns None when its condition does not hold on the (already filtered) data, including
when there is too little of it. The analyses behind the rules are public, so the dashboard's lens
overlays show the same numbers as the blindspot that points at them. Statistics come from the
other engines.
"""

import calendar
import datetime as dt
import math
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd

from app.services import InsufficientDataError, finite_values
from app.services.distributions import describe
from app.services.hypothesis import compare_two_groups, wilson_ci
from app.services.interpret import format_p
from app.services.modeling import (
    KitagawaResult,
    ModelComparison,
    ShrinkageResult,
    eb_beta_binomial_shrink,
    kitagawa_decomposition,
    naive_vs_adjusted,
)
from app.services.timeseries import analyze_timeseries

# --- Thresholds -----------------------------------------------------------------------------

ALPHA = 0.05
MIN_N = 30  # smallest cell any rule will draw a conclusion from (API.md: n < 30 is too little)
PHANTOM_MIN_DROP_PCT = 3.0  # a smaller month-on-month fall would not alarm anyone
SMALL_CAMPAIGN_N = MIN_N  # a leader below this many sessions is a small sample
MIN_CAMPAIGNS = 5  # fewer comparisons than this is not a multiple-testing problem
APPARENT_WINNER_RATIO = 1.2  # some campaign must look at least 20% better than the pool
WHALE_MIN_MEAN_RISE_PCT = 10.0  # a surge worth celebrating
WHALE_MIN_SKEW = 3.0  # DATA_SPEC T4's definition of a whale tail
WHALE_TOP_SHARE = 0.01  # "a few orders": those above the 99th percentile ...
WHALE_EXPLAINS = 0.5  # ... without which the rise shrinks to less than this share of itself
CHANGEPOINT_MIN_SHIFT_PCT = 10.0  # latency steps below this are not worth a card

PROMO_CODE = "SAVE20"
PAID_SOCIAL = "Paid Social"
LATENCY_METRIC = "checkout_latency_ms"
PROMO_CONTROLS = ("tenure_days", "tier")


# --- Calendar periods -----------------------------------------------------------------------


@dataclass(frozen=True)
class Period:
    """A calendar month (`"2026-11"`) or quarter (`"2026-Q3"`)."""

    label: str
    start: dt.date
    end: dt.date


def _full_periods(start: dt.date, end: dt.date, months: int) -> list[Period]:
    """Calendar blocks of `months` months lying wholly inside [start, end], oldest first."""
    found = []
    year, month = start.year, (start.month - 1) // months * months + 1
    while (year, month) <= (end.year, end.month):
        last_month = month + months - 1
        first = dt.date(year, month, 1)
        last = dt.date(year, last_month, calendar.monthrange(year, last_month)[1])
        if first >= start and last <= end:
            label = f"{year}-{month:02d}" if months == 1 else f"{year}-Q{(month - 1) // 3 + 1}"
            found.append(Period(label, first, last))
        month += months
        if month > 12:
            year, month = year + 1, 1
    return found


def last_two_months(start: dt.date, end: dt.date) -> tuple[Period, Period] | None:
    """(previous, latest) full calendar months in the range, or None when there are fewer."""
    found = _full_periods(start, end, 1)
    return (found[-2], found[-1]) if len(found) >= 2 else None


def last_two_quarters(start: dt.date, end: dt.date) -> tuple[Period, Period] | None:
    """(earlier, later) full calendar quarters in the range, or None when there are fewer."""
    found = _full_periods(start, end, 3)
    return (found[-2], found[-1]) if len(found) >= 2 else None


# --- Shared analyses ------------------------------------------------------------------------


@dataclass(frozen=True)
class ChannelQuarter:
    sessions: int
    orders: int
    conversion_pct: float
    spend: float
    ci_low_pct: float  # Wilson interval; 0 to 100 without sessions
    ci_high_pct: float


@dataclass(frozen=True)
class ChannelDecomposition:
    """Per-channel quarter cells and the rate/mix split; channels follow `kitagawa.segments`."""

    channels: list[str]
    cells: list[tuple[ChannelQuarter, ChannelQuarter]]
    overall: tuple[ChannelQuarter, ChannelQuarter]
    kitagawa: KitagawaResult


def _channel_quarter(row: Mapping[str, Any] | None) -> ChannelQuarter:
    if row is None or int(row["sessions"]) == 0:
        spend = 0.0 if row is None else float(row["spend"])
        return ChannelQuarter(0, 0, 0.0, spend, 0.0, 100.0)
    sessions, orders = int(row["sessions"]), int(row["orders"])
    interval = wilson_ci(orders, sessions)
    return ChannelQuarter(
        sessions,
        orders,
        float(row["conversion_pct"]),
        float(row["spend"]),
        interval.ci_low_pct,
        interval.ci_high_pct,
    )


def channel_decomposition(
    funnel: pd.DataFrame, quarters: tuple[Period, Period]
) -> ChannelDecomposition:
    """Kitagawa split of a `get_channel_funnel` frame between two quarters.

    Raises InsufficientDataError when either quarter has no sessions.
    """
    rows = {(r["channel"], r["quarter"]): r for r in funnel.to_dict("records")}
    labels = [q.label for q in quarters]
    totals = [rows.get(("Overall", label)) for label in labels]
    if any(total is None or int(total["sessions"]) == 0 for total in totals):
        raise InsufficientDataError(f"no sessions match in both {labels[0]} and {labels[1]}")
    channels = sorted({str(c) for c in funnel.loc[~funnel["is_overall"].astype(bool), "channel"]})
    cells = [tuple(_channel_quarter(rows.get((c, label))) for label in labels) for c in channels]
    rates = [[cell[i].orders / cell[i].sessions if cell[i].sessions else math.nan for cell in cells]
             for i in (0, 1)]  # fmt: skip
    mixes = [[cell[i].sessions for cell in cells] for i in (0, 1)]
    split = kitagawa_decomposition(
        rates[0], mixes[0], rates[1], mixes[1], segments=channels, names=(labels[0], labels[1])
    )
    return ChannelDecomposition(
        channels, cells, tuple(_channel_quarter(total) for total in totals), split
    )


def campaign_shrinkage(campaigns: pd.DataFrame) -> ShrinkageResult:
    """EB shrinkage and BH-FDR over a `get_campaigns` frame; rows keep the frame's order."""
    return eb_beta_binomial_shrink(
        campaigns["orders"].to_numpy(),
        campaigns["sessions"].to_numpy(),
        labels=[str(i) for i in campaigns["campaign_id"]],
        fdr_q=ALPHA,
    )


def mean_excluding_top(values: np.ndarray, share: float = WHALE_TOP_SHARE) -> float:
    """Mean of the values at or below the (1 - share) quantile, linearly interpolated.

    The same rule as the dashboard's client-side "exclude top 1%" toggle.
    """
    kept = finite_values(values, "values")
    return float(kept[kept <= np.quantile(kept, 1 - share)].mean())


def promo_models(orders: pd.DataFrame) -> ModelComparison:
    """DATA_SPEC T5: net margin on SAVE20, alone and holding tenure and tier equal."""
    return naive_vs_adjusted(orders, "net_margin", ["promo"], list(PROMO_CONTROLS), "ols")


@dataclass(frozen=True)
class LatencyShift:
    """An accepted level shift in one device's daily checkout latency.

    `shift_pct` is relative to the mean since the previous shift (or the start of the series).
    """

    device: str
    date: dt.date
    magnitude: float
    shift_pct: float
    p_value: float
    recovered: bool  # a later shift took the level back down by at least half of this one


def latency_shifts(latency: pd.DataFrame) -> list[LatencyShift]:
    """Level shifts per device in a `(date, device, value)` frame of daily mean latency.

    Devices whose series is too short or too gappy to decompose contribute nothing.
    """
    found = []
    for device, group in latency.groupby("device", sort=True):
        series = pd.Series(
            group["value"].to_numpy(dtype=float), index=pd.DatetimeIndex(group["date"])
        ).sort_index()
        series = series.reindex(pd.date_range(series.index[0], series.index[-1]))
        try:
            shifts = analyze_timeseries(series, "D", 1).changepoints
        except InsufficientDataError:
            continue
        since = series.index[0]
        for i, shift in enumerate(shifts):
            at = pd.Timestamp(shift.date)
            before = float(series[(series.index >= since) & (series.index < at)].mean())
            if not before > 0:
                continue
            recovered = any(later.magnitude <= -0.5 * shift.magnitude for later in shifts[i + 1 :])
            found.append(
                LatencyShift(
                    str(device),
                    shift.date,
                    shift.magnitude,
                    100 * shift.magnitude / before,
                    shift.p_value,
                    recovered,
                )
            )
            since = at
    return found


# --- Rules ----------------------------------------------------------------------------------


def _preset(
    module: str, params: dict[str, Any], filters: Mapping[str, Any], **overrides: Any
) -> dict[str, Any]:
    return {"module": module, "params": params, "filters": {**filters, **overrides}}


def _between(first: Period, last: Period) -> dict[str, str]:
    return {"date_from": first.start.isoformat(), "date_to": last.end.isoformat()}


def _month_name(period: Period) -> str:
    return f"{calendar.month_name[period.start.month]} {period.start.year}"


def phantom_crisis(
    monthly: pd.DataFrame, months: tuple[Period, Period] | None, filters: Mapping[str, Any]
) -> dict[str, Any] | None:
    """Conversion fell by a visible amount that a two-proportion test cannot tell from noise.

    `monthly` is a `get_monthly_kpis` frame. Needs both months with at least MIN_N sessions, a
    relative drop of at least PHANTOM_MIN_DROP_PCT and p >= ALPHA.
    """
    if months is None or monthly.empty:
        return None
    rows = monthly.set_index("period")
    if any(m.label not in rows.index for m in months):
        return None
    sessions = [int(rows.loc[m.label, "sessions"]) for m in months]
    orders = [int(rows.loc[m.label, "orders"]) for m in months]
    if min(sessions) < MIN_N or orders[0] == 0:
        return None
    samples = [np.r_[np.ones(k), np.zeros(n - k)] for k, n in zip(orders, sessions, strict=True)]
    test = compare_two_groups(
        samples[0], samples[1], "two_proportion", names=(months[0].label, months[1].label), n_boot=1
    )
    delta = test.relative_lift_pct
    if delta is None or delta > -PHANTOM_MIN_DROP_PCT or test.p_value < ALPHA:
        return None
    return {
        "id": "bs-phantom-crisis",
        "kind": "phantom_crisis",
        "severity": "info",
        "target": "kpi",
        "title": "The conversion drop is within normal noise",
        "summary": (
            f"Conversion fell {-delta:.1f}% from {_month_name(months[0])} to "
            f"{_month_name(months[1])}, but with no real change a gap at least this large would "
            f"still appear about {100 * test.p_value:.0f}% of the time."
        ),
        "evidence": {
            "p_value": test.p_value,
            "z": test.statistic,
            "delta_pct": delta,
        },
        "investigate": _preset(
            "hypothesis",
            {
                "metric": "converted",
                "group_by": "month",
                "groups": [months[0].label, months[1].label],
                "alpha": ALPHA,
            },
            filters,
            **_between(*months),
        ),
    }


def simpson(
    funnel: pd.DataFrame, quarters: tuple[Period, Period] | None, filters: Mapping[str, Any]
) -> dict[str, Any] | None:
    """Every channel's conversion moved one way while the overall rate moved the other.

    `funnel` is a `get_channel_funnel` frame. Every channel needs MIN_N sessions in both quarters.
    """
    if quarters is None or funnel.empty:
        return None
    try:
        split = channel_decomposition(funnel, quarters)
    except InsufficientDataError:
        return None
    result = split.kitagawa
    if not result.simpson_detected or any(
        cell.sessions < MIN_N for pair in split.cells for cell in pair
    ):
        return None
    shifted = max(result.segments, key=lambda s: abs(s.share_b_pct - s.share_a_pct))
    shift_pp = shifted.share_b_pct - shifted.share_a_pct
    social = next((s for s in result.segments if s.segment == PAID_SOCIAL), None)
    rose = result.total_change_pp < 0  # channels rose while the total fell
    count = len(split.channels)
    earlier, later = (q.label for q in quarters)
    return {
        "id": "bs-simpson",
        "kind": "simpson",
        "severity": "critical",
        "target": "channel",
        "title": (
            "Every channel improved while the total fell"
            if rose
            else "Every channel declined while the total rose"
        ),
        "summary": (
            f"Conversion {'rose' if rose else 'fell'} in all {count} channels from {earlier} to "
            f"{later}. The overall rate {'fell' if rose else 'rose'} because the traffic mix "
            f"moved: {shifted.segment}'s share changed by {shift_pp:+.1f} points."
        ),
        "evidence": {
            "rate_effect_pp": result.rate_effect_pp,
            "mix_effect_pp": result.mix_effect_pp,
            "paid_social_share_change_pp": (
                0.0 if social is None else social.share_b_pct - social.share_a_pct
            ),
            "shifted_channel": shifted.segment,
            "shifted_channel_share_change_pp": shift_pp,
        },
        "investigate": _preset(
            "hypothesis",
            {"metric": "converted", "group_by": "quarter", "groups": [earlier, later]},
            filters,
            **_between(*quarters),
        ),
    }


def small_sample(campaigns: pd.DataFrame, filters: Mapping[str, Any]) -> dict[str, Any] | None:
    """The top campaign by raw conversion is tiny, loses first place once shrunk, and is no
    different from the pooled rate after BH-FDR. `campaigns` is a `get_campaigns` frame.
    """
    if len(campaigns) < 2:
        return None
    result = campaign_shrinkage(campaigns)
    at = int(np.argmax([row.raw_pct for row in result.rows]))
    top = result.rows[at]
    if top.trials >= SMALL_CAMPAIGN_N or top.shrunk_rank <= 1 or top.significant:
        return None
    name = str(campaigns["campaign_name"].iloc[at])
    return {
        "id": "bs-small-sample",
        "kind": "small_sample",
        "severity": "warn",
        "target": "campaigns",
        "title": "The top campaign is a small-sample mirage",
        "summary": (
            f"{name} leads on {top.trials} sessions. After shrinkage toward the portfolio average "
            f"it ranks {top.shrunk_rank} of {len(result.rows)}."
        ),
        "evidence": {
            "campaign": name,
            "n_sessions": top.trials,
            "raw_pct": top.raw_pct,
            "shrunk_pct": top.shrunk_pct,
            "shrunk_rank": top.shrunk_rank,
        },
        "investigate": _preset(
            "hypothesis", {"metric": "converted", "group_by": "campaign_name"}, filters
        ),
    }


def multiple_testing(campaigns: pd.DataFrame, filters: Mapping[str, Any]) -> dict[str, Any] | None:
    """Many campaigns are compared, some look like winners, and none survives BH-FDR."""
    if len(campaigns) < MIN_CAMPAIGNS:
        return None
    result = campaign_shrinkage(campaigns)
    best = max(row.raw_pct for row in result.rows)
    if result.n_significant or best < APPARENT_WINNER_RATIO * result.pooled_rate_pct:
        return None
    return {
        "id": "bs-multiple-testing",
        "kind": "multiple_testing",
        "severity": "info",
        "target": "campaigns",
        "title": "No campaign survives multiple-testing correction",
        "summary": (
            f"With {len(result.rows)} campaigns compared at once, apparent winners are expected by "
            "chance. None differs from the pooled rate after Benjamini-Hochberg correction."
        ),
        "evidence": {
            "campaigns_tested": len(result.rows),
            "significant_after_bh": result.n_significant,
            "min_q_value": min(row.q_value for row in result.rows),
        },
        "investigate": _preset(
            "hypothesis",
            {"metric": "converted", "group_by": "campaign_name", "alpha": ALPHA},
            filters,
        ),
    }


def whale_skew(
    orders: pd.DataFrame, quarters: tuple[Period, Period] | None, filters: Mapping[str, Any]
) -> dict[str, Any] | None:
    """Mean order value surged, but mostly because of the top 1% of orders.

    `orders` is a `get_order_values` frame. Needs MIN_N orders per quarter, a mean rise of at
    least WHALE_MIN_MEAN_RISE_PCT, skewness above WHALE_MIN_SKEW in the later quarter, and a rise
    without the top 1% (above the 99th percentile) below WHALE_EXPLAINS of the full rise.
    """
    if quarters is None or orders.empty:
        return None
    groups = [orders[orders["period"] == q.label] for q in quarters]
    if min(len(g) for g in groups) < MIN_N:
        return None
    values = [g["gross_revenue"].to_numpy(dtype=float) for g in groups]
    means = [float(v.mean()) for v in values]
    medians = [float(np.median(v)) for v in values]
    if means[0] <= 0 or medians[0] <= 0:
        return None
    mean_change = 100 * (means[1] / means[0] - 1)
    median_change = 100 * (medians[1] / medians[0] - 1)
    trimmed = [mean_excluding_top(v) for v in values]
    trimmed_change = 100 * (trimmed[1] / trimmed[0] - 1)
    skew = describe(values[1]).summary.skew
    if (
        mean_change < WHALE_MIN_MEAN_RISE_PCT
        or skew <= WHALE_MIN_SKEW
        or trimmed_change >= WHALE_EXPLAINS * mean_change
    ):
        return None
    wholesale = int(groups[1]["is_wholesale"].astype(bool).sum())
    earlier, later = (q.label for q in quarters)
    culprit = "wholesale orders" if wholesale else "very large orders"
    median_move = f"{'rose' if median_change >= 0 else 'fell'} {abs(median_change):.0f}%"
    return {
        "id": "bs-whale-skew",
        "kind": "whale_skew",
        "severity": "warn",
        "target": "aov",
        "title": f"A few {culprit} drive the AOV surge",
        "summary": (
            f"Mean order value rose {mean_change:.0f}% from {earlier} to {later} while the median "
            f"{median_move}. Without the top 1% of orders the mean changes by "
            f"{trimmed_change:+.1f}%."
            + (f" {later} holds {wholesale} wholesale orders." if wholesale else "")
        ),
        "evidence": {
            "mean_change_pct": mean_change,
            "median_change_pct": median_change,
            "skew": skew,
            "wholesale_orders": wholesale,
            "mean_change_excl_top1pct": trimmed_change,
        },
        "investigate": _preset(
            "distribution",
            {"metric": "gross_revenue", "trim_pct": 5},
            filters,
            **_between(quarters[1], quarters[1]),
        ),
    }


def confounding(orders: pd.DataFrame, filters: Mapping[str, Any]) -> dict[str, Any] | None:
    """SAVE20 goes with higher net margin per order, and with lower once tenure and tier are held
    equal. `orders` has `net_margin`, boolean `promo`, `tenure_days` and `tier`. Needs MIN_N
    orders with and without the code, and both effects significant at ALPHA.
    """
    if orders.empty:
        return None
    used = orders["promo"].astype(bool)
    if min(int(used.sum()), int((~used).sum())) < MIN_N:
        return None
    try:
        models = promo_models(orders)
    except InsufficientDataError:
        return None
    naive = next(c for c in models.naive if c.term == "promo")
    adjusted = next(c for c in models.adjusted if c.term == "promo")
    if not (naive.estimate > 0 > adjusted.estimate):
        return None
    if naive.p_value >= ALPHA or adjusted.p_value >= ALPHA:
        return None
    held = " and ".join(
        {"tenure_days": "tenure", "tier": "tier"}[c]
        for c in PROMO_CONTROLS
        if c not in models.dropped_controls
    )
    return {
        "id": "bs-confounding",
        "kind": "confounding",
        "severity": "critical",
        "target": "aov",
        "title": "The promo looks profitable only because of who uses it",
        "summary": (
            f"{PROMO_CODE} orders earn ${naive.estimate:.2f} more net margin than other orders, "
            f"but at the same {held} the code goes with ${-adjusted.estimate:.2f} less per order."
        ),
        "evidence": {
            "naive_effect_usd": naive.estimate,
            "adjusted_effect_usd": adjusted.estimate,
            "adjusted_p_value": adjusted.p_value,
            "naive_p_value": naive.p_value,
        },
        "investigate": _preset(
            "regression",
            {
                "outcome": "net_margin",
                "predictors": ["promo"],
                "controls": list(PROMO_CONTROLS),
                "family": "ols",
            },
            filters,
        ),
    }


def changepoint(latency: pd.DataFrame, filters: Mapping[str, Any]) -> dict[str, Any] | None:
    """A device's checkout latency stepped up by at least CHANGEPOINT_MIN_SHIFT_PCT and has not
    come back down. Reports the largest such step. `latency` is a daily-by-device frame.
    """
    if latency.empty:
        return None
    slowdowns = [
        s
        for s in latency_shifts(latency)
        if s.shift_pct >= CHANGEPOINT_MIN_SHIFT_PCT and not s.recovered
    ]
    if not slowdowns:
        return None
    worst = max(slowdowns, key=lambda s: s.shift_pct)
    month = calendar.month_name[worst.date.month]
    return {
        "id": "bs-changepoint",
        "kind": "changepoint",
        "severity": "critical",
        "target": "trend",
        "title": f"{worst.device.capitalize()} checkout slowed down in {month}",
        "summary": (
            f"{worst.device.capitalize()} checkout latency stepped up {worst.shift_pct:.0f}% "
            f"around {worst.date.isoformat()} ({format_p(worst.p_value)}) and has not recovered."
        ),
        "evidence": {
            "date": worst.date.isoformat(),
            "shift_ms": worst.magnitude,
            "shift_pct": worst.shift_pct,
            "p_value": worst.p_value,
            "device": worst.device,
        },
        "investigate": _preset(
            "timeseries",
            {"metric": LATENCY_METRIC, "freq": "D", "horizon": 30},
            filters,
            devices=[worst.device],
        ),
    }


def detect_blindspots(
    *,
    monthly: pd.DataFrame,
    months: tuple[Period, Period] | None,
    funnel: pd.DataFrame,
    order_values: pd.DataFrame,
    quarters: tuple[Period, Period] | None,
    campaigns: pd.DataFrame,
    promo_orders: pd.DataFrame,
    latency: pd.DataFrame,
    filters: Mapping[str, Any],
) -> list[dict[str, Any]]:
    """Run all seven rules and return the ones that fire, in the order of the API fixture.

    `filters` is the request's JSON-safe filter object; each preset starts from it.
    """
    found = [
        phantom_crisis(monthly, months, filters),
        simpson(funnel, quarters, filters),
        small_sample(campaigns, filters),
        whale_skew(order_values, quarters, filters),
        confounding(promo_orders, filters),
        changepoint(latency, filters),
        multiple_testing(campaigns, filters),
    ]
    return [spot for spot in found if spot is not None]
