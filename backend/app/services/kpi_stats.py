"""KPI verdicts and the revenue bridge payload (L-KPI; API.md Wave 5 pins 1-3).

Pure functions: arrays and numbers in, pin-shaped dicts out. The statistics come from
`services/inference.py` (L-STATS-CORE); this module picks the estimand for each tile, pairs every
interval with the p-value and TOST p that invert it, and maps the result onto `Verdict`.

- **Flows** (sessions, revenue, net profit) are compared per calendar day. The estimate is pin 2's
  raw per-day ratio, 100 (total_b / days_b) / (total_a / days_a) - 100, so the headline and the
  test use the same number. Its interval is Welch's t on the daily values with a delta-method
  relative interval (`inference.per_day_change` without dates: its relative change *is* the raw
  per-day ratio when every calendar day is in the series). The toolkit's day-of-week adjusted
  estimate goes into `method`, for Statistical Details.
- **Conversion** uses Newcombe's hybrid score interval for p_b - p_a on effective counts
  (Kish): both months' sessions and orders are divided by the design effect of the difference,
  deff = Var_clustered(p_b - p_a) / Var_binomial(p_b - p_a), with the clustered variance from
  `inference.cluster_ratio_difference` (customers are clusters, may appear in both months;
  anonymous sessions are singletons). Dividing both counts keeps the rates, so the estimate is the
  plain difference. deff is floored at 1, a deliberate conservative choice: a raw deff below 1
  (e.g. one order per customer per month, or the same customers in both months) would narrow
  the interval below the binomial one, and the floor keeps it at least that wide.
- **AOV** compares retail means (wholesale accounts left out) with Welch's t interval, test and
  TOST (`inference.welch_mean_difference`; a BCa bootstrap interval of a skewed mean rejects too
  often). Orders are treated as independent: the order queries carry no customer id, and on the
  default story the customer design effect is 1.0-1.1 (cluster-robust SE within 0.2% of Welch's).
"""

from __future__ import annotations

import datetime as dt
import math
from dataclasses import dataclass
from typing import Any, Literal

import numpy as np
import pandas as pd
from scipy import stats

from app.services import InsufficientDataError
from app.services import inference as inf

CI_LEVEL = 0.95
N_BOOT_BRIDGE = 2000
MIN_N = 30  # API.md: fewer than 30 observations is too little to test (blindspots.MIN_N)
DEFAULT_THRESHOLDS: dict[str, float] = {
    "sessions": 5.0,  # % per day
    "conversion": 0.5,  # pp
    "revenue": 5.0,  # % per day
    "aov": 5.0,  # USD
    "net_margin": 5.0,  # % per day
}

VerdictUnit = Literal["pp", "pct", "usd", "count", "ms", "units"]
VerdictBasis = Literal["per_day", "total", "rate", "mean", "median"]


# --- Shared -------------------------------------------------------------------------------


def month_label(day: dt.date) -> str:
    """'Nov 2026'."""
    return day.strftime("%b %Y")


def comparison_window(previous: dt.date, latest: dt.date, *, per_day: bool = False) -> str:
    """API.md Wave 5 pin 5: '<latest> vs <previous>' plus ' · per day' on a per-day basis."""
    window = f"{month_label(latest)} vs {month_label(previous)}"
    return f"{window} · per day" if per_day else window


def insufficient(unit: VerdictUnit, basis: VerdictBasis, threshold: float, why: str) -> dict:
    """A verdict with nothing to test: the state says so and the numbers are null."""
    return {
        "state": "insufficient_data",
        "estimate": None,
        "ci_low": None,
        "ci_high": None,
        "ci_level": CI_LEVEL,
        "relative_pct": None,
        "unit": unit,
        "threshold": threshold,
        "p_value": None,
        "tost_p": None,
        "method": why,
        "basis": basis,
    }


def _verdict(
    estimate: float,
    ci_low: float,
    ci_high: float,
    threshold: float,
    p_value: float,
    tost_p: float,
    *,
    unit: VerdictUnit,
    basis: VerdictBasis,
    method: str,
    relative_pct: float | None,
) -> dict[str, Any]:
    """The pinned Verdict dict; the state comes from `inference.verdict` (the interval decides)."""
    result = inf.verdict(estimate, ci_low, ci_high, threshold, p_value, tost_p, ci_level=CI_LEVEL)
    return {
        "state": result.state,
        "estimate": result.estimate,
        "ci_low": result.ci_low,
        "ci_high": result.ci_high,
        "ci_level": CI_LEVEL,
        "relative_pct": relative_pct,
        "unit": unit,
        "threshold": threshold,
        "p_value": _probability(p_value),
        "tost_p": _probability(tost_p),
        "method": method,
        "basis": basis,
    }


def _probability(p: float) -> float:
    return float(min(max(p, 0.0), 1.0))


def _pct(value: float | None, digits: int = 2) -> str:
    if value is None or not math.isfinite(value):
        return "n/a"
    return f"{value:+.{digits}f}%".replace("-", "−")


# --- Flows: per-day change ----------------------------------------------------------------


@dataclass(frozen=True)
class FlowChange:
    """The per-day verdict of a flow plus the figures the tile prints."""

    verdict: dict[str, Any]
    per_day_previous: float
    per_day_value: float


def _t_crit(df: float) -> float:
    """Two-sided t critical value at CI_LEVEL."""
    return float(stats.t.ppf(1 - (1 - CI_LEVEL) / 2, df))


def flow_verdict(
    daily_a: np.ndarray,
    daily_b: np.ndarray,
    dates_a: Any,
    dates_b: Any,
    threshold: float,
    *,
    enough: bool = True,
) -> FlowChange:
    """Per-day change of a flow, b vs a (pin 2): raw per-day ratio, Welch interval, TOST.

    `daily_*` hold one value per calendar day (0 on days without sessions), so their means are
    total / calendar days. `enough` is False when the counts behind the flow are below MIN_N.
    """
    a, b = np.asarray(daily_a, dtype=float), np.asarray(daily_b, dtype=float)
    per_day_a = float(a.sum() / a.size) if a.size else 0.0
    per_day_b = float(b.sum() / b.size) if b.size else 0.0

    def none(why: str) -> FlowChange:
        return FlowChange(insufficient("pct", "per_day", threshold, why), per_day_a, per_day_b)

    if not enough:
        return none(f"Too few observations to test (fewer than {MIN_N})")
    if per_day_a <= 0:
        return none("No percent change: the previous month's total is zero or negative")
    if a.size > 1 and per_day_a <= _t_crit(a.size - 1) * float(a.std(ddof=1)) / math.sqrt(a.size):
        # The previous level's own interval reaches zero, so the ratio's interval (Fieller) is
        # unbounded and the delta-method one would be meaningless.
        return none(
            "No percent change: the previous month's per-day level is too close to zero to "
            "divide by (its interval includes zero)"
        )
    try:
        raw = inf.per_day_change(a, b, alpha=1 - CI_LEVEL)
    except InsufficientDataError as error:
        return none(str(error))
    rel, se, df = raw.relative_pct, raw.relative_se_pct, raw.df
    if rel is None or se is None:
        return none("No percent change: the previous month's total is zero or negative")
    if se > 0:
        stat = rel / se
        p_value = float(2 * stats.t.sf(abs(stat), df))
        tost_p = inf.tost_normal(rel, se, threshold, df=df, alpha=(1 - CI_LEVEL) / 2).p_value
    else:  # every day identical in both months: the change is known exactly
        p_value = 1.0 if rel == 0 else 0.0
        tost_p = 0.0 if abs(rel) < threshold else 1.0
    method = (
        "Welch t-test on daily values (total ÷ calendar days), delta-method interval on the "
        f"percent change, {raw.days_a} vs {raw.days_b} days"
    )
    try:
        weekday = inf.per_day_change(a, b, dates_a=dates_a, dates_b=dates_b, alpha=1 - CI_LEVEL)
    except InsufficientDataError:
        weekday = None
    if weekday is not None and weekday.dow_adjusted:
        method += (
            f". Day-of-week adjusted (OLS with weekday effects): {_pct(weekday.relative_pct)} "
            f"[{_pct(weekday.relative_ci_low_pct)}, {_pct(weekday.relative_ci_high_pct)}], "
            f"p = {weekday.p_value:.4f}"
        )
    verdict = _verdict(
        rel,
        float(raw.relative_ci_low_pct),
        float(raw.relative_ci_high_pct),
        threshold,
        p_value,
        tost_p,
        unit="pct",
        basis="per_day",
        method=method,
        relative_pct=rel,
    )
    return FlowChange(verdict, per_day_a, per_day_b)


# --- Conversion: clustered Newcombe -------------------------------------------------------


@dataclass(frozen=True)
class ConversionChange:
    verdict: dict[str, Any]
    design_effect: float | None
    n_clusters: int | None


def conversion_verdict(
    clusters_a: Any,
    clusters_b: Any,
    threshold_pp: float,
) -> ConversionChange:
    """Conversion change b - a in pp: Newcombe on effective counts, clustered by customer.

    `clusters_*` are frames with `customer_id` (null for anonymous sessions), `sessions` and
    `orders`, one row per customer (or anonymous session) per month.
    """
    ka, na = int(clusters_a["orders"].sum()), int(clusters_a["sessions"].sum())
    kb, nb = int(clusters_b["orders"].sum()), int(clusters_b["sessions"].sum())

    def none(why: str) -> ConversionChange:
        return ConversionChange(insufficient("pp", "rate", threshold_pp, why), None, None)

    if min(na, nb) < MIN_N:
        return none(f"Too few sessions to test (fewer than {MIN_N})")
    if not 0 < threshold_pp < 100:
        raise ValueError("the conversion threshold must lie between 0 and 100 points")
    try:
        clustered = inf.cluster_ratio_difference(
            clusters_a["orders"].to_numpy(dtype=float),
            clusters_b["orders"].to_numpy(dtype=float),
            n_a=clusters_a["sessions"].to_numpy(dtype=float),
            n_b=clusters_b["sessions"].to_numpy(dtype=float),
            cluster_a=_ids(clusters_a["customer_id"]),
            cluster_b=_ids(clusters_b["customer_id"]),
            alpha=1 - CI_LEVEL,
        )
    except InsufficientDataError as error:
        return none(str(error))
    pa, pb = ka / na, kb / nb
    binomial = pa * (1 - pa) / na + pb * (1 - pb) / nb
    raw_deff = clustered.se**2 / binomial if binomial > 0 else 1.0
    deff = max(1.0, raw_deff) if math.isfinite(raw_deff) else 1.0
    eff = (ka / deff, na / deff, kb / deff, nb / deff)
    low, high = inf._newcombe(*eff, 1 - CI_LEVEL)
    p_value = inf._newcombe_p(*eff)
    delta = threshold_pp / 100
    tost_p = max(inf._newcombe_tail(*eff, -delta), inf._newcombe_tail(*eff, delta, complement=True))
    diff_pp = 100 * (pb - pa)
    method = (
        "Newcombe hybrid score interval and test, clustered by customer (anonymous sessions "
        f"count alone): design effect {raw_deff:.3f}"
        + (" (floored at 1)" if raw_deff < 1 else "")
        + f", {clustered.n_clusters:,} clusters, effective sessions {na / deff:,.0f} vs "
        f"{nb / deff:,.0f}"
    )
    verdict = _verdict(
        diff_pp,
        100 * low,
        100 * high,
        threshold_pp,
        p_value,
        tost_p,
        unit="pp",
        basis="rate",
        method=method,
        relative_pct=100 * (pb / pa - 1) if pa > 0 else None,
    )
    return ConversionChange(verdict, raw_deff, clustered.n_clusters)


def _ids(column: Any) -> list[Any]:
    """Customer ids as plain objects, with None for anonymous sessions."""
    return [None if pd.isna(v) else int(v) for v in column.tolist()]


# --- Average order value: retail mean with Welch's t --------------------------------------


def aov_verdict(values_a: np.ndarray, values_b: np.ndarray, threshold_usd: float) -> dict:
    """Change in the retail mean order value (USD): Welch t interval, p-value and TOST p."""
    a, b = np.asarray(values_a, dtype=float), np.asarray(values_b, dtype=float)
    if min(a.size, b.size) < MIN_N:
        return insufficient(
            "usd", "mean", threshold_usd, f"Too few retail orders to test (fewer than {MIN_N})"
        )
    try:
        welch = inf.welch_mean_difference(a, b, threshold=threshold_usd, alpha=1 - CI_LEVEL)
    except InsufficientDataError:
        return insufficient(
            "usd", "mean", threshold_usd, "Retail order values do not vary, so no test is possible"
        )
    method = (
        "Welch t interval on the difference in mean retail order value; p-value and TOST use the "
        f"same t distribution, {a.size:,} vs {b.size:,} orders"
    )
    return _verdict(
        welch.estimate,
        welch.ci_low,
        welch.ci_high,
        threshold_usd,
        welch.p_value,
        welch.tost_p,
        unit="usd",
        basis="mean",
        method=method,
        relative_pct=100 * (b.mean() / a.mean() - 1) if a.mean() > 0 else None,
    )


# --- Revenue bridge ------------------------------------------------------------------------

BRIDGE_LABELS = {
    "calendar_days": "Calendar days",
    "traffic_per_day": "Traffic per day",
    "conversion": "Conversion",
    "aov": "Average order value",
    "margin_pct": "Net margin %",
}
BRIDGE_UNITS = {
    "calendar_days": "count",
    "traffic_per_day": "count",
    "conversion": "pct",
    "aov": "usd",
    "margin_pct": "pct",
}


@dataclass(frozen=True)
class BridgeInput:
    """Daily totals of one month (one entry per calendar day)."""

    sessions: np.ndarray
    orders: np.ndarray
    revenue: np.ndarray
    profit: np.ndarray


def _factors(month: BridgeInput, with_margin: bool) -> dict[str, float]:
    days = month.sessions.size
    s, o, r = (float(v.sum()) for v in (month.sessions, month.orders, month.revenue))
    factors = {"calendar_days": float(days)}
    factors["traffic_per_day"] = s / days if days else 0.0
    factors["conversion"] = o / s if s > 0 else 0.0
    factors["aov"] = r / o if o > 0 else 0.0
    if with_margin:
        factors["margin_pct"] = float(month.profit.sum()) / r if r > 0 else 0.0
    return factors


def bridge_data(
    previous: BridgeInput, latest: BridgeInput, target: Literal["revenue", "net_profit"]
) -> dict[str, Any]:
    """Pin 3's `RevenueBridgeData` fields (without `segment_note`), from the observed totals.

    Every factor must be positive in both months, else InsufficientDataError (422).
    """
    with_margin = target == "net_profit"
    fa, fb = _factors(previous, with_margin), _factors(latest, with_margin)
    bad = [k for k in fa if fa[k] <= 0 or fb[k] <= 0]
    if bad:
        names = ", ".join(BRIDGE_LABELS[k].lower() for k in bad)
        raise InsufficientDataError(
            f"the bridge needs every factor to be positive in both months ({names} is not)"
        )
    total_a = float((previous.profit if with_margin else previous.revenue).sum())
    total_b = float((latest.profit if with_margin else latest.revenue).sum())
    logs = {k: math.log(fb[k] / fa[k]) for k in fa}
    total_log = math.log(total_b / total_a)
    weight = inf._log_mean(total_b, total_a)
    scale = {"conversion": 100.0, "margin_pct": 100.0}
    steps = [
        {
            "id": k,
            "label": BRIDGE_LABELS[k],
            "previous": fa[k] * scale.get(k, 1.0),
            "current": fb[k] * scale.get(k, 1.0),
            "unit": BRIDGE_UNITS[k],
            "log_change": logs[k],
            "effect_pct": 100 * math.expm1(logs[k]),
            "effect_usd": weight * logs[k],
        }
        for k in fa
    ]
    return {
        "target": target,
        "previous_total": total_a,
        "current_total": total_b,
        "total_usd": total_b - total_a,
        "total_pct": 100 * math.expm1(total_log),
        "total_log_change": total_log,
        "steps": steps,
    }


def bridge_overlay(
    previous: BridgeInput, latest: BridgeInput, target: Literal["revenue", "net_profit"]
) -> dict[str, Any]:
    """Pin 3's `RevenueBridgeOverlay`: day-bootstrap intervals from `inference.revenue_bridge`."""
    profit = target == "net_profit"
    result = inf.revenue_bridge(
        previous.sessions,
        previous.orders,
        previous.revenue,
        latest.sessions,
        latest.orders,
        latest.revenue,
        profit_a=previous.profit if profit else None,
        profit_b=latest.profit if profit else None,
        n_boot=N_BOOT_BRIDGE,
        alpha=1 - CI_LEVEL,
    )
    return {
        "method": (
            "Day bootstrap: days resampled with replacement within each month, keeping each "
            "day's sessions, orders and revenue together; percentile intervals. Days are "
            f"treated as independent. Seed {result.seed}"
        ),
        "resamples": result.n_boot,
        "ci_level": CI_LEVEL,
        "steps": [
            {
                "id": c.name,
                "ci_low_usd": c.usd_ci_low,
                "ci_high_usd": c.usd_ci_high,
                "ci_low_pct": c.pct_ci_low,
                "ci_high_pct": c.pct_ci_high,
            }
            for c in result.components
        ],
    }
