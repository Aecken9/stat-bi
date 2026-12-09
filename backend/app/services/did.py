"""Difference-in-differences on a weekly treated-minus-control gap series (API.md Wave 6 pin 3).

Pure functions: frames in, dataclasses or dicts out; no FastAPI. The design is pinned:

- Every day gets `rel_period = floor((date - event_date) / 7)`; the bins `-pre_weeks ..
  post_weeks - 1` are both the event-study periods and the clusters (`G` of them).
- Each bin has an arm mean per arm (pooled over its rows, or per day for flow counts) and a gap
  `gap_w = treated_w - control_w`.
- ATT = mean(post gaps) - mean(pre gaps), Welch SE across bins, t(G - 1). That equals the
  static two-way fixed-effects DiD on equal-weight weekly cells and is invariant to any shock the
  two arms share within a week.
- Leads and lags: `gap_w - gap_ref` (ref = the last pre bin, normally -1), SE `s_gap * sqrt(2)`
  with `s_gap` the pooled within-pre / within-post residual SD of the gaps, t(G - 2).
- Pre-trend: OLS slope of the pre gaps on `rel_period`, t(pre - 2).
- Fewer than `MIN_CLUSTERS` bins: the t(G - 1) reference is too optimistic or too coarse, so the
  p-value, interval and TOST come from a seeded wild cluster bootstrap-t instead (Rademacher
  weights, six-point Webb weights below 10 bins; `inference.wild_cluster_bootstrap_diff`).
"""

import datetime as dt
import math
import sys
from dataclasses import dataclass
from typing import Any, Literal

import numpy as np
import pandas as pd
from scipy import stats

from app.schemas import EvidenceLevel, Interpretation
from app.services import SEED, InsufficientDataError, inference
from app.services.interpret import assumption, build_interpretation, format_number, format_p

Kind = Literal["mean", "per_day"]

MIN_BINS_EACH_SIDE = 2
MIN_CLUSTERS = 12  # fewer relative-week bins and the t(G - 1) reference is the only guard
SERIAL_CORRELATION_LIMIT = 0.40
DAYS_PER_MONTH = 365.25 / 12
EVIDENCE: EvidenceLevel = "quasi_experimental"
TINY_P = sys.float_info.min  # analytic p-values are never reported as exactly 0


def relative_period(dates: Any, event_date: dt.date) -> np.ndarray:
    """`floor((date - event_date) / 7)` for each date."""
    days = (pd.to_datetime(pd.Series(dates)) - pd.Timestamp(event_date)).dt.days.to_numpy()
    return np.floor_divide(days, 7).astype(int)


def window_bounds(event_date: dt.date, pre_weeks: int, post_weeks: int) -> tuple[dt.date, dt.date]:
    """First and last day of the `pre_weeks` + `post_weeks` relative-week window."""
    return (
        event_date - dt.timedelta(days=7 * pre_weeks),
        event_date + dt.timedelta(days=7 * post_weeks - 1),
    )


def _p_two_sided(t_stat: float, df: float) -> float:
    return max(float(2 * stats.t.sf(abs(t_stat), df)), TINY_P)


# --- Weekly cells ---------------------------------------------------------------------------


def weekly_cells(
    daily: pd.DataFrame,
    event_date: dt.date,
    pre_weeks: int,
    post_weeks: int,
    *,
    kind: Kind,
    span: tuple[dt.date, dt.date],
    scale: float = 1.0,
) -> pd.DataFrame:
    """Arm means per relative-week bin from per-day, per-arm sums.

    `daily` has `date`, `arm` ("treated" | "control"), `n` (rows with a value) and `total` (sum of
    the values; for `kind="per_day"` the day's count). `span` is the range of days the data can
    cover (dataset bounds); per-day means divide by the bin's days inside it, so a day without
    rows counts as zero. `scale` multiplies every mean (100 turns 0/1 rates into percent).

    Returns one row per bin with data in both arms, ordered by `rel_period`: `rel_period`,
    `period_start`, `treated_value`, `control_value`, `treated_n`, `control_n`, `days`.
    """
    start, end = window_bounds(event_date, pre_weeks, post_weeks)
    first, last = max(start, span[0]), min(end, span[1])
    if first > last:
        return pd.DataFrame(
            columns=["rel_period", "period_start", "treated_value", "control_value",
                     "treated_n", "control_n", "days"]
        )  # fmt: skip
    frame = daily.copy()
    frame["date"] = pd.to_datetime(frame["date"])
    frame = frame[(frame["date"] >= pd.Timestamp(first)) & (frame["date"] <= pd.Timestamp(last))]
    frame["rel_period"] = relative_period(frame["date"], event_date)
    # An arm with no rows in a bin unstacks to NaN: it has 0 rows and a 0 total.
    sums = frame.groupby(["rel_period", "arm"])[["n", "total"]].sum().unstack("arm").fillna(0)
    calendar = pd.date_range(first, last)
    days = pd.Series(relative_period(calendar, event_date)).value_counts()
    rows = []
    for w in range(-pre_weeks, post_weeks):
        n_days = int(days.get(w, 0))
        # Flows count a bin without rows as zero; a mean needs rows in both arms.
        if n_days == 0 or (w not in sums.index and kind != "per_day"):
            continue
        cell = sums.loc[w] if w in sums.index else None
        values, counts = {}, {}
        for arm in ("treated", "control"):
            n = float(cell.get(("n", arm), 0)) if cell is not None else 0.0
            total = float(cell.get(("total", arm), 0)) if cell is not None else 0.0
            counts[arm] = int(n)
            if kind == "per_day":
                values[arm] = scale * total / n_days
            else:
                values[arm] = scale * total / n if n > 0 else math.nan
        if not all(math.isfinite(v) for v in values.values()):
            continue
        rows.append(
            {
                "rel_period": w,
                "period_start": event_date + dt.timedelta(days=7 * w),
                "treated_value": values["treated"],
                "control_value": values["control"],
                "treated_n": counts["treated"],
                "control_n": counts["control"],
                "days": n_days,
            }
        )
    return pd.DataFrame(rows)


def cell_counts(cells: pd.DataFrame) -> dict[str, int]:
    """Rows behind each arm before and after the event, summed over the bins that survive.

    A bin dropped by `weekly_cells` (no rows in one arm) contributes nothing, so the counts match
    the means they sit next to in `group_means`.
    """
    post = cells["rel_period"] >= 0 if not cells.empty else pd.Series(dtype=bool)
    counts = {}
    for arm in ("treated", "control"):
        n = cells[f"{arm}_n"] if f"{arm}_n" in cells else pd.Series(0, index=cells.index)
        counts[f"n_{arm}_pre"] = int(n[~post].sum())
        counts[f"n_{arm}_post"] = int(n[post].sum())
    return counts


def daily_points(
    daily: pd.DataFrame,
    event_date: dt.date,
    pre_weeks: int,
    post_weeks: int,
    *,
    kind: Kind,
    span: tuple[dt.date, dt.date],
    scale: float = 1.0,
) -> list[dict[str, Any]]:
    """`ParallelTrendPoint`s per day (rel_period = days from the event), both arms present."""
    start, end = window_bounds(event_date, pre_weeks, post_weeks)
    first, last = max(start, span[0]), min(end, span[1])
    frame = daily.copy()
    frame["date"] = pd.to_datetime(frame["date"])
    sums = frame.groupby(["date", "arm"])[["n", "total"]].sum().unstack("arm").fillna(0)
    points = []
    for day in pd.date_range(first, last) if first <= last else []:
        values, counts = {}, {}
        for arm in ("treated", "control"):
            row = sums.loc[day] if day in sums.index else None
            n = float(row.get(("n", arm), 0)) if row is not None else 0.0
            total = float(row.get(("total", arm), 0)) if row is not None else 0.0
            counts[arm] = int(n)
            values[arm] = scale * total if kind == "per_day" else (scale * total / n if n else None)
        if values["treated"] is None or values["control"] is None:
            continue
        points.append(
            {
                "rel_period": (day.date() - event_date).days,
                "period_start": day.date(),
                "treated_value": float(values["treated"]),
                "control_value": float(values["control"]),
                "treated_n": counts["treated"],
                "control_n": counts["control"],
            }
        )
    return points


# --- Estimation -----------------------------------------------------------------------------


@dataclass(frozen=True)
class EventStudyEstimate:
    rel_period: int
    period_start: dt.date
    estimate: float
    se: float | None
    ci_low: float | None
    ci_high: float | None
    p_value: float | None
    is_reference: bool


@dataclass(frozen=True)
class PreTrend:
    """Slope t-test of the pre-event gaps on `rel_period` (`df = n_pre - 2`).

    With two pre bins there is no residual degree of freedom: `p_value` is None and the check
    does not pass (parallel trends cannot be checked, so they are not assumed).
    """

    slope: float | None
    slope_se: float | None
    df: int
    p_value: float | None
    passed: bool
    lead_periods: int
    max_abs_lead: float | None


@dataclass(frozen=True)
class DidEstimate:
    att: float
    se: float
    df: int
    t_stat: float
    p_value: float
    ci_low: float
    ci_high: float
    alpha: float
    n_clusters: int
    n_pre: int
    n_post: int
    s_gap: float
    lag1_autocorr: float | None
    reference_period: int
    gaps: pd.Series
    treated_pre: float
    treated_post: float
    control_pre: float
    control_post: float
    control_shift_p: float | None
    event_study: tuple[EventStudyEstimate, ...]
    pre_trend: PreTrend
    bootstrap: inference.WildClusterBootstrap | None = None

    @property
    def treated_diff(self) -> float:
        return self.treated_post - self.treated_pre

    @property
    def control_diff(self) -> float:
        return self.control_post - self.control_pre


def _lag1(residuals: pd.Series) -> float | None:
    """Lag-1 autocorrelation over pairs of adjacent relative weeks (index differs by 1).

    A week dropped from the window breaks the chain rather than pairing its neighbours. The pair
    straddling the event (-1, 0) counts. None with fewer than 2 adjacent pairs or no variation.
    """
    rel = residuals.index.to_numpy(dtype=int)
    values = residuals.to_numpy(dtype=float)
    adjacent = np.diff(rel) == 1
    if int(adjacent.sum()) < 2:
        return None
    a, b = values[:-1][adjacent], values[1:][adjacent]
    if a.std() == 0 or b.std() == 0:
        return None
    return float(np.corrcoef(a, b)[0, 1])


def _pre_trend(pre: pd.Series, leads: list[EventStudyEstimate], alpha: float) -> PreTrend:
    x, y = pre.index.to_numpy(dtype=float), pre.to_numpy(dtype=float)
    df = y.size - 2
    lead_values = [abs(p.estimate) for p in leads if not p.is_reference and p.rel_period < 0]
    max_abs_lead = max(lead_values) if lead_values else None
    if df < 1:
        slope = float(np.polyfit(x, y, 1)[0]) if y.size == 2 else None
        return PreTrend(slope, None, max(df, 0), None, False, len(lead_values), max_abs_lead)
    fit = stats.linregress(x, y)
    slope, slope_se = float(fit.slope), float(fit.stderr)
    if slope_se > 0:
        p = _p_two_sided(slope / slope_se, df)
    else:  # the pre gaps lie exactly on a line
        p = 1.0 if slope == 0 else TINY_P
    return PreTrend(slope, slope_se, df, p, p >= alpha, len(lead_values), max_abs_lead)


def estimate_did(cells: pd.DataFrame, *, alpha: float = 0.05) -> DidEstimate:
    """The pinned DiD estimate from `weekly_cells` output.

    Raises InsufficientDataError with fewer than 2 bins on either side of the event, or when the
    gaps do not vary (the standard error would be 0).
    """
    if not 0 < alpha < 1:
        raise ValueError("alpha must lie strictly between 0 and 1")
    if cells.empty:
        raise InsufficientDataError("no relative week has data in both arms")
    cells = cells.sort_values("rel_period")
    rel = cells["rel_period"].to_numpy(dtype=int)
    gaps = pd.Series(
        cells["treated_value"].to_numpy(float) - cells["control_value"].to_numpy(float), index=rel
    )
    pre, post = gaps[gaps.index < 0], gaps[gaps.index >= 0]
    if pre.size < MIN_BINS_EACH_SIDE or post.size < MIN_BINS_EACH_SIDE:
        raise InsufficientDataError(
            f"Event Impact needs at least {MIN_BINS_EACH_SIDE} relative weeks with data in both "
            f"arms before and after the event; found {pre.size} before and {post.size} after"
        )
    n_pre, n_post, g = pre.size, post.size, gaps.size
    att = float(post.mean() - pre.mean())
    se = math.sqrt(pre.var(ddof=1) / n_pre + post.var(ddof=1) / n_post)
    if not se > 0:
        raise InsufficientDataError(
            "the weekly treated-minus-control gaps do not vary, so their standard error is zero"
        )
    df = g - 1
    t_stat = att / se
    q = float(stats.t.isf(alpha / 2, df))
    p_value = _p_two_sided(t_stat, df)
    ci_low, ci_high = att - q * se, att + q * se
    bootstrap = None
    if g < MIN_CLUSTERS:  # too few clusters for t(G - 1): wild cluster bootstrap-t
        bootstrap = inference.wild_cluster_bootstrap_diff(
            gaps.to_numpy(dtype=float), gaps.index.to_numpy() >= 0, alpha=alpha, seed=SEED
        )
        p_value, ci_low, ci_high = bootstrap.p_value, bootstrap.ci_low, bootstrap.ci_high

    residuals = pd.concat([pre - pre.mean(), post - post.mean()])
    s_gap = math.sqrt(float(residuals @ residuals) / (g - 2))
    se_w = s_gap * math.sqrt(2)
    df_w = g - 2
    q_w = float(stats.t.isf(alpha / 2, df_w))
    reference = int(pre.index.max())
    starts = dict(zip(rel, cells["period_start"], strict=True))
    points = []
    for w, gap in gaps.items():
        if w == reference:
            points.append(EventStudyEstimate(w, starts[w], 0.0, None, None, None, None, True))
            continue
        estimate = float(gap - gaps[reference])
        p = _p_two_sided(estimate / se_w, df_w) if se_w > 0 else None
        low, high = (estimate - q_w * se_w, estimate + q_w * se_w) if se_w > 0 else (None, None)
        points.append(EventStudyEstimate(w, starts[w], estimate, se_w, low, high, p, False))

    by_rel = cells.set_index("rel_period")
    treated, control = by_rel["treated_value"], by_rel["control_value"]
    control_pre, control_post = control[control.index < 0], control[control.index >= 0]
    control_se = math.sqrt(
        control_pre.var(ddof=1) / control_pre.size + control_post.var(ddof=1) / control_post.size
    )
    control_shift_p = (
        _p_two_sided((control_post.mean() - control_pre.mean()) / control_se, df)
        if control_se > 0
        else None
    )
    return DidEstimate(
        att=att, se=se, df=df, t_stat=t_stat, p_value=p_value, ci_low=ci_low,
        ci_high=ci_high, alpha=alpha, n_clusters=g, n_pre=n_pre, n_post=n_post, s_gap=s_gap,
        lag1_autocorr=_lag1(residuals), reference_period=reference, gaps=gaps,
        treated_pre=float(treated[treated.index < 0].mean()),
        treated_post=float(treated[treated.index >= 0].mean()),
        control_pre=float(control_pre.mean()), control_post=float(control_post.mean()),
        control_shift_p=control_shift_p, event_study=tuple(points),
        pre_trend=_pre_trend(pre, points, alpha), bootstrap=bootstrap,
    )  # fmt: skip


# --- Revenue at stake -----------------------------------------------------------------------


def monthly_dollar_impact(
    estimate: DidEstimate, *, volume_per_day: float, value_per_unit: float, rate_pp: bool
) -> dict[str, float] | None:
    """USD per month if the change holds: `att x volume/month x value` (att / 100 for rates).

    Only the ATT's uncertainty enters the interval; volume and value are taken as known.
    """
    if not (volume_per_day > 0 and math.isfinite(value_per_unit) and value_per_unit > 0):
        return None
    factor = volume_per_day * DAYS_PER_MONTH * value_per_unit / (100.0 if rate_pp else 1.0)
    return {
        "per_month": estimate.att * factor,
        "ci_low": estimate.ci_low * factor,
        "ci_high": estimate.ci_high * factor,
    }


# --- Response assembly ----------------------------------------------------------------------


@dataclass(frozen=True)
class MetricSpec:
    """How the response names and measures a metric."""

    name: str
    label: str  # prose name, e.g. "checkout latency"
    unit: Literal["pp", "pct", "usd", "count", "ms", "units"]
    basis: Literal["per_day", "total", "rate", "mean", "median", "rank"]
    threshold: float | None


def _upper_first(text: str) -> str:
    """Upper-case the first character only, so "VIP" and "Paid Social" keep their casing."""
    return text[:1].upper() + text[1:]


def _fmt(value: float | None, unit: str) -> str:
    if value is None or not math.isfinite(value):
        return "n/a"
    if unit == "ms":
        return format_number(value, "ms")
    if unit == "usd":
        return format_number(value, "usd")
    if unit == "pp":
        return f"{format_number(value)} pp"
    return format_number(value)


def _signed(value: float, unit: str) -> str:
    text = _fmt(abs(value), unit)
    return f"{'+' if value >= 0 else '-'}{text}"


def _boot_name(boot: inference.WildClusterBootstrap) -> str:
    weights = "six-point Webb weights" if boot.weights == "webb" else "Rademacher weights"
    return f"{boot.n_boot:,} draws, {weights}, seed {boot.seed}"


def _verdict(est: DidEstimate, spec: MetricSpec, threshold: float | None) -> dict[str, Any]:
    tost_p = None
    boot = est.bootstrap
    if threshold is not None and boot is not None:
        tost_p = inference.wild_cluster_tost_p(
            est.gaps.to_numpy(dtype=float),
            est.gaps.index.to_numpy() >= 0,
            threshold,
            n_boot=boot.n_boot,
            seed=boot.seed,
            weights=boot.weights,
        )
    elif threshold is not None:
        tost_p = inference.tost_normal(
            est.att, est.se, threshold, df=est.df, alpha=est.alpha / 2
        ).p_value
    result = inference.verdict(
        est.att, est.ci_low, est.ci_high, threshold, est.p_value, tost_p, ci_level=1 - est.alpha
    )
    relative = est.att / est.treated_pre * 100 if est.treated_pre != 0 else None
    return {
        "state": result.state,
        "estimate": est.att,
        "ci_low": est.ci_low,
        "ci_high": est.ci_high,
        "ci_level": 1 - est.alpha,
        "relative_pct": relative,
        "unit": spec.unit,
        "threshold": threshold,
        "p_value": est.p_value,
        "tost_p": tost_p,
        "method": (
            f"Weekly treated-minus-control gap DiD across {est.n_clusters} relative-week bins, "
            + (
                f"wild cluster bootstrap-t ({_boot_name(boot)}); "
                if boot is not None
                else f"t(df = {est.df}); "
            )
            + "lead/lag SE from pooled gap residual SD"
        ),
        "basis": spec.basis,
    }


def _pre_trend_payload(est: DidEstimate, spec: MetricSpec) -> dict[str, Any]:
    pt = est.pre_trend
    if pt.p_value is None:
        note = (
            f"Only {est.n_pre} pre-event relative weeks: too few to test the pre-event trend "
            "(a slope test needs at least 3)."
        )
    else:
        verdict = (
            "no detectable pre-trend"
            if pt.passed
            else "the arms were already drifting apart before the event"
        )
        note = (
            f"Pre-event weekly gap slope is {_signed(pt.slope or 0.0, spec.unit)} per week "
            f"(SE {_fmt(pt.slope_se, spec.unit)}, t-test df = {pt.df}, {format_p(pt.p_value)}): "
            f"{verdict}."
        )
    return {
        "joint_p_value": pt.p_value,
        "passed": pt.passed,
        "lead_periods": pt.lead_periods,
        "max_abs_lead": pt.max_abs_lead,
        "slope": pt.slope,
        "slope_se": pt.slope_se,
        "test": "slope_t",
        "note": note,
    }


def _assumptions(
    est: DidEstimate,
    spec: MetricSpec,
    *,
    treated: str,
    control: str,
    pre_weeks: int,
    post_weeks: int,
    extra: list[tuple[str, bool, str]],
) -> list[Any]:
    pt = est.pre_trend
    if pt.p_value is None:
        parallel_note = (
            f"Cannot be checked with {est.n_pre} pre-event weeks; widen the pre-event window to "
            "at least 3 weeks."
        )
    else:
        parallel_note = (
            f"Linear slope across {est.n_pre} pre-event relative weeks is "
            f"{_signed(pt.slope or 0.0, spec.unit)} per week ({format_p(pt.p_value)})."
        )
    g = est.n_clusters
    clusters_note = (
        f"{g} relative-week bins (floor((date - event_date)/7)) in the {pre_weeks}-week pre / "
        f"{post_weeks}-week post window (minimum {MIN_CLUSTERS})."
    )
    if est.bootstrap is not None:
        clusters_note += (
            f" With fewer than {MIN_CLUSTERS} clusters the p-value and interval come from a wild "
            f"cluster bootstrap ({_boot_name(est.bootstrap)}) instead of t({g - 1}); with so few "
            "weeks it is still approximate."
        )
    r1 = est.lag1_autocorr
    if r1 is None:
        serial_ok, serial_note = (
            True,
            (
                "Fewer than two pairs of adjacent weeks with data, so lag-1 autocorrelation "
                "cannot be estimated."
            ),
        )
    else:
        # One-sided (API.md Wave 6 pin 3, 2026-12-09): only positive correlation shrinks the SE.
        serial_ok = r1 <= SERIAL_CORRELATION_LIMIT
        serial_note = f"Lag-1 autocorrelation of weekly gap residuals is {r1:+.2f}"
        if not serial_ok:
            serial_note += (
                f" (above +{SERIAL_CORRELATION_LIMIT:.2f}: positive week-to-week correlation "
                "makes the weekly gap SE too small, so the interval may be too narrow)."
            )
        elif r1 < -SERIAL_CORRELATION_LIMIT:
            serial_note += (
                f" (below -{SERIAL_CORRELATION_LIMIT:.2f}: negative week-to-week correlation "
                "makes the weekly gap SE conservative, so the interval errs on the wide side)."
            )
        else:
            serial_note += f" (at most +{SERIAL_CORRELATION_LIMIT:.2f})."
    shift_p = est.control_shift_p
    control_moved = shift_p is not None and shift_p < est.alpha
    if control_moved and spec.threshold is not None:
        control_moved = abs(est.control_diff) >= spec.threshold
    control_note = (
        f"{_upper_first(control)} {spec.label} moved {_signed(est.control_diff, spec.unit)} across "
        f"the same boundary ({format_p(shift_p)})."
    )
    if control_moved:
        control_note += (
            " The control arm shifted too: check whether something else happened on that date."
        )
    checks = [
        assumption("Parallel pre-trends", pt.passed, parallel_note),
        assumption("Enough clusters for relative-week inference", g >= MIN_CLUSTERS, clusters_note),
        assumption("No serial correlation across relative weeks", serial_ok, serial_note),
        assumption("No concurrent control shock", not control_moved, control_note),
    ]
    checks += [assumption(name, ok, note) for name, ok, note in extra]
    return checks


def _interpretation(
    est: DidEstimate,
    spec: MetricSpec,
    verdict: dict[str, Any],
    *,
    event_date: dt.date,
    segment_by: str,
    treated: str,
    control: str,
    assumptions: list[Any],
    dollar: dict[str, float] | None,
) -> Interpretation:
    when = f"{event_date:%b} {event_date.day}"
    pct = int(round((1 - est.alpha) * 100))
    ci = f"{pct}% CI [{_signed(est.ci_low, spec.unit)}, {_signed(est.ci_high, spec.unit)}]"
    relative = verdict["relative_pct"]
    rel_text = f"{relative:+.1f}%, " if relative is not None else ""
    change = f"{_signed(est.att, spec.unit)} ({rel_text}{ci}, {format_p(est.p_value)})"
    state = verdict["state"]
    if state == "clear_change":
        direction = "rose" if est.att > 0 else "fell"
        headline = (
            f"{_upper_first(treated)} {spec.label} {direction} by {_fmt(abs(est.att), spec.unit)} "
            f"relative to {control} after {when}"
        )
    elif state == "no_meaningful_change":
        headline = (
            f"No meaningful change in {treated} {spec.label} relative to {control} after {when}"
        )
    else:
        headline = (
            f"Unclear whether {treated} {spec.label} changed relative to {control} after {when}"
        )
    takeaway = (
        f"Comparing {treated} with {control} ({segment_by}) before and after {when}, "
        f"{treated} {spec.label} moved {change} more than {control}."
    )
    pt = est.pre_trend
    if pt.p_value is None:
        takeaway += (
            " Caution: the pre-event window is too short to check that the two arms were "
            "moving in parallel, so this estimate rests on an untested assumption."
        )
    elif not pt.passed:
        takeaway += (
            f" Caution: the arms were already diverging before the event (pre-trend "
            f"{format_p(pt.p_value)}), so this estimate likely mixes the event with an existing "
            "trend; do not read it as the event's effect."
        )
    else:
        takeaway += f" Pre-event trends were parallel ({format_p(pt.p_value)})."
    if est.bootstrap is not None:
        takeaway += (
            f" Only {est.n_clusters} weekly clusters, so the interval and p-value come from a "
            "wild cluster bootstrap; treat them as approximate."
        )
    if dollar is not None:
        takeaway += (
            f" If it holds, that is about {_signed(dollar['per_month'], 'usd')} per month "
            f"({_signed(dollar['ci_low'], 'usd')} to {_signed(dollar['ci_high'], 'usd')})."
        )
    if state == "clear_change" and pt.passed:
        action = (
            f"Investigate what changed for {treated} on {when}; the timing lines up with a shift "
            f"that {control} did not share."
        )
    elif state == "clear_change":
        action = (
            "Before acting, pick a control segment that tracked the treated one before the "
            "event, or shorten the pre-event window to the stable period."
        )
    elif state == "no_meaningful_change":
        action = "No action needed on this metric for this event."
    else:
        action = "Widen the window or wait for more post-event weeks before deciding."
    statistics = {
        f"att_{spec.unit}": est.att,
        f"se_{spec.unit}": est.se,
        "t": est.t_stat,
        "p_value": est.p_value,
        "df": float(est.df),
        f"pre_trend_slope_{spec.unit}_per_wk": pt.slope,
        "pre_trend_p": pt.p_value,
        f"gap_resid_sd_{spec.unit}": est.s_gap,
        "gap_lag1_autocorr": est.lag1_autocorr,
        "n_clusters": float(est.n_clusters),
    }
    if est.bootstrap is not None:
        statistics["wild_bootstrap_draws"] = float(est.bootstrap.n_boot)
    return build_interpretation(
        headline=headline,
        takeaway=takeaway,
        action=action,
        test="Weekly treated-minus-control gap DiD (relative-week clusters)"
        + (", wild cluster bootstrap-t" if est.bootstrap is not None else ""),
        statistics=statistics,
        assumptions=assumptions,
        notes=(
            f"Quasi-experimental design: estimates the differential shift in {treated} relative "
            f"to {control} using weekly treated-minus-control gaps (equal weight per relative "
            "week), assuming no unobserved shock specific to the treated arm at the event and "
            "weak week-to-week residual serial correlation. Lead/lag intervals use the pooled "
            f"residual SD of the gaps (t with {est.n_clusters - 2} df)."
            + (
                " The headline p-value, interval and equivalence test use the wild cluster "
                f"bootstrap ({_boot_name(est.bootstrap)}); lead/lag intervals stay on t."
                if est.bootstrap is not None
                else ""
            )
        ),
        evidence_level=EVIDENCE,
    )


def build_response(
    est: DidEstimate,
    cells: pd.DataFrame,
    spec: MetricSpec,
    *,
    event_date: dt.date,
    segment_by: str,
    treated: str,
    control: str,
    pre_weeks: int,
    post_weeks: int,
    freq: Literal["W", "D"],
    dollar: dict[str, float] | None,
    extra_assumptions: list[tuple[str, bool, str]],
    daily: list[dict[str, Any]] | None,
    sql: list[dict[str, Any]],
) -> dict[str, Any]:
    """The `EventImpactResponse` payload (a dict the router validates).

    The `n_*` counts in `group_means` come from `cells` (see `cell_counts`); `daily` replaces
    the weekly parallel-trends points when `freq == "D"`.
    """
    threshold = spec.threshold
    verdict = _verdict(est, spec, threshold)
    assumptions = _assumptions(
        est, spec, treated=treated, control=control, pre_weeks=pre_weeks,
        post_weeks=post_weeks, extra=extra_assumptions,
    )  # fmt: skip
    interpretation = _interpretation(
        est, spec, verdict, event_date=event_date, segment_by=segment_by, treated=treated,
        control=control, assumptions=assumptions, dollar=dollar,
    )  # fmt: skip
    weekly_points = [
        {
            "rel_period": int(row.rel_period),
            "period_start": row.period_start,
            "treated_value": float(row.treated_value),
            "control_value": float(row.control_value),
            "treated_n": int(getattr(row, "treated_n", 0)),
            "control_n": int(getattr(row, "control_n", 0)),
        }
        for row in cells.sort_values("rel_period").itertuples()
    ]
    return {
        "metric": spec.name,
        "event_date": event_date,
        "segment_by": segment_by,
        "treated": treated,
        "control": control,
        "freq": freq,
        "att": est.att,
        "se": est.se,
        "ci_low": est.ci_low,
        "ci_high": est.ci_high,
        "p_value": est.p_value,
        "unit": spec.unit,
        "cluster_unit": "week",
        "n_clusters": est.n_clusters,
        "df": est.df,
        "verdict": verdict,
        "pre_trend": _pre_trend_payload(est, spec),
        "group_means": {
            "treated_pre": est.treated_pre,
            "treated_post": est.treated_post,
            "control_pre": est.control_pre,
            "control_post": est.control_post,
            "treated_diff": est.treated_diff,
            "control_diff": est.control_diff,
            **cell_counts(cells),
        },
        "event_study": [
            {
                "rel_period": p.rel_period,
                "period_start": p.period_start,
                "estimate": p.estimate,
                "ci_low": p.ci_low,
                "ci_high": p.ci_high,
                "p_value": p.p_value,
                "is_reference": p.is_reference,
            }
            for p in est.event_study
        ],
        "parallel_trends": daily if freq == "D" and daily is not None else weekly_points,
        "dollar_impact": dollar,
        "interpretation": interpretation,
        "sql": sql,
    }
