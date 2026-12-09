"""Inference toolkit for Wave 5: verdicts, intervals, power and decompositions.

Pure functions (arrays or numbers in, frozen dataclasses out). The W5b lanes wire them into the
KPI tiles, the Stat Lab and the Lens cards (docs/stats-audit.md); interpretation prose stays with
those lanes. Conventions:

- Differences are always second group minus first (`b - a`), as in `services/hypothesis.py`.
- Fields named `*_pct` are percent, `*_pp` percentage points; p-values are 0 to 1. Other rates
  are fractions (0 to 1).
- Every random draw comes from `numpy.random.default_rng(seed)` with `seed=SEED` by default.
- Intervals are two-sided at level 1 - alpha unless a docstring says otherwise.
"""

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any, Literal

import numpy as np
import pandas as pd
from scipy import optimize, special, stats

from app.services import SEED, InsufficientDataError, finite_values, to_float_array
from app.services.hypothesis import wilson_bounds
from app.services.interpret import Unit, format_number

Verdict = Literal["clear_change", "inconclusive", "no_meaningful_change"]


def _check_alpha(alpha: float, name: str = "alpha") -> None:
    if not 0 < alpha < 1:
        raise ValueError(f"{name} must be strictly between 0 and 1")


def _check_one_sided(alpha: float) -> None:
    """TOST runs two one-sided tests at `alpha` each: it needs 0 < alpha < 0.5."""
    if not 0 < alpha < 0.5:
        raise ValueError("alpha must lie strictly between 0 and 0.5 for a one-sided test")


def _snap(diff: float, se: float, scale: float) -> tuple[float, float]:
    """Treat a difference or SE within rounding of zero (relative to the data's `scale`) as 0.

    An exact fit (constant series, a pure weekday pattern) leaves ~1e-14 noise in both, and
    their ratio would otherwise be an arbitrary "significant" statistic.
    """
    tol = 64 * np.finfo(float).eps * max(scale, np.finfo(float).tiny)
    return (0.0 if abs(diff) <= tol else diff), (0.0 if se <= tol else se)


def _signed_stat(diff: float, se: float) -> float:
    """diff / se; with se = 0, 0 for no difference and +/-inf otherwise (a certain change)."""
    if se > 0:
        return diff / se
    return 0.0 if diff == 0 else math.copysign(math.inf, diff)


def _z(alpha: float) -> float:
    """Two-sided standard normal critical value z_{1 - alpha/2}."""
    return float(stats.norm.isf(alpha / 2))


def _count(value: float, name: str) -> int:
    if not math.isfinite(value) or value != int(value) or value < 0:
        raise ValueError(f"{name} must be a non-negative whole number")
    return int(value)


def _counts(k: float, n: float, label: str) -> tuple[int, int]:
    k, n = _count(k, f"successes_{label}"), _count(n, f"trials_{label}")
    if n < 1:
        raise InsufficientDataError(f"group {label} needs at least one trial")
    if k > n:
        raise ValueError(f"successes_{label} cannot exceed trials_{label}")
    return k, n


def _percentile_ci(draws: np.ndarray, alpha: float, axis: int = 0) -> tuple[Any, Any]:
    low, high = np.quantile(draws, [alpha / 2, 1 - alpha / 2], axis=axis)
    return low, high


# --- 1. Three-state verdict and TOST ---------------------------------------------------------


@dataclass(frozen=True)
class VerdictResult:
    """A change classified for the UI (stats-audit D1; API.md Wave 5 pin 1).

    `excludes_zero` and `within_threshold` are the two facts the state is built from, so the
    detail text can still say "small but measurable" for a sub-threshold change that excludes 0.
    `p_agrees` checks p < 1 - ci_level against the interval excluding 0, `tost_agrees` checks
    tost_p < (1 - ci_level) / 2 against the interval lying inside +/- threshold; None when the
    p-value (or the threshold) was not supplied.
    """

    state: Verdict
    estimate: float
    ci_low: float
    ci_high: float
    ci_level: float
    threshold: float | None
    excludes_zero: bool
    within_threshold: bool
    p_value: float | None
    tost_p: float | None
    p_agrees: bool | None
    tost_agrees: bool | None
    reason: str


def verdict(
    estimate: float,
    ci_low: float,
    ci_high: float,
    threshold: float | None,
    p_value: float | None = None,
    tost_p: float | None = None,
    *,
    ci_level: float = 0.95,
) -> VerdictResult:
    """Three-state verdict on a change, read from its reported interval (API.md Wave 5 pin 1).

    Rule, in this order: **no meaningful change** if the interval lies strictly inside
    (-threshold, +threshold), even when it excludes 0 (a real change smaller than the smallest
    change worth acting on is not worth acting on); else **clear change** if it excludes 0; else
    **inconclusive**. A 0 exactly on a bound counts as spanning 0. `threshold` is in the
    estimate's units and must be positive; with None there is no equivalence test and the state
    is never no meaningful change.

    There is no `insufficient_data` state here: callers map InsufficientDataError (or too few
    rows to test) to it themselves.

    The interval decides; the p-values are cross-checks. A `ci_level` interval inside
    +/- threshold is TOST at (1 - ci_level) / 2 per side (Schuirmann 1987), so pass that as
    `alpha` to `tost_means` / `tost_proportions` (0.025 for a 95% interval).
    """
    _check_alpha(1 - ci_level, "1 - ci_level")
    values = (estimate, ci_low, ci_high) + (() if threshold is None else (threshold,))
    if not all(math.isfinite(v) for v in values):
        raise ValueError("estimate, interval and threshold must be finite")
    if ci_low > ci_high:
        raise ValueError("ci_low must not exceed ci_high")
    if threshold is not None and threshold <= 0:
        raise ValueError("threshold must be positive")
    excludes_zero = ci_low > 0 or ci_high < 0
    within = threshold is not None and -threshold < ci_low and ci_high < threshold
    if within:
        state: Verdict = "no_meaningful_change"
        reason = f"The interval lies inside +/-{threshold:g}, the smallest change worth acting on"
        if excludes_zero:
            reason += "; the change is real but small"
    elif excludes_zero:
        state = "clear_change"
        reason = "The interval excludes zero"
    else:
        state = "inconclusive"
        reason = (
            "The interval includes zero"
            if threshold is None
            else f"The interval includes zero and changes of {threshold:g} or more"
        ) + ": the data cannot tell them apart"
    alpha = 1 - ci_level
    p_agrees = None if p_value is None else (p_value < alpha) == excludes_zero
    tost_agrees = None if tost_p is None or threshold is None else (tost_p < alpha / 2) == within
    return VerdictResult(
        state, float(estimate), float(ci_low), float(ci_high), ci_level,
        None if threshold is None else float(threshold), excludes_zero, within, p_value, tost_p,
        p_agrees, tost_agrees, reason,
    )  # fmt: skip


@dataclass(frozen=True)
class TostResult:
    """Two one-sided tests of equivalence within +/- threshold (Schuirmann 1987).

    `p_lower` tests H0: diff <= -threshold, `p_upper` tests H0: diff >= +threshold; `p_value` is
    the larger. `ci_low`/`ci_high` are the matching 1 - 2*alpha interval, in the same units as
    `estimate` (percentage points for proportions).
    """

    estimate: float
    threshold: float
    se: float
    p_lower: float
    p_upper: float
    p_value: float
    df: float | None
    ci_low: float
    ci_high: float
    alpha: float
    equivalent: bool
    method: str


def _welch(a: np.ndarray, b: np.ndarray) -> tuple[float, float, float]:
    """Difference in means b - a, its Welch standard error and Welch-Satterthwaite df."""
    va, vb = a.var(ddof=1) / a.size, b.var(ddof=1) / b.size
    se = math.sqrt(va + vb)
    df = (va + vb) ** 2 / (va**2 / (a.size - 1) + vb**2 / (b.size - 1)) if se > 0 else math.inf
    return float(b.mean() - a.mean()), se, float(df)


def tost_means(a: Any, b: Any, threshold: float, *, alpha: float = 0.05) -> TostResult:
    """TOST for a difference in means b - a with Welch's standard error.

    t_L = (d + delta) / se with p_L = P(T_df > t_L); t_U = (d - delta) / se with
    p_U = P(T_df < t_U); df is Welch-Satterthwaite. Equivalent when max(p_L, p_U) < alpha.
    """
    _check_one_sided(alpha)
    if not threshold > 0:
        raise ValueError("threshold must be positive")
    x, y = finite_values(a, "a", 2), finite_values(b, "b", 2)
    diff, se, df = _welch(x, y)
    if se == 0:
        raise InsufficientDataError("both groups are constant: the standard error is zero")
    p_lower = float(stats.t.sf((diff + threshold) / se, df))
    p_upper = float(stats.t.cdf((diff - threshold) / se, df))
    half = float(stats.t.isf(alpha, df)) * se
    p_value = max(p_lower, p_upper)
    return TostResult(
        diff, threshold, se, p_lower, p_upper, p_value, df, diff - half, diff + half, alpha,
        p_value < alpha, "Welch TOST (two one-sided t-tests)",
    )  # fmt: skip


def tost_normal(
    estimate: float,
    se: float,
    threshold: float,
    *,
    df: float | None = None,
    alpha: float = 0.05,
) -> TostResult:
    """TOST for any estimate whose interval is estimate +/- q * se (Wald, or t with `df`).

    p_L = P(T > (d + delta)/se), p_U = P(T < (d - delta)/se), with T normal or t_df; the matching
    interval is the 1 - 2*alpha one. Use it with the interval it matches: `per_day_change`
    (`diff_per_day`/`se`, or `relative_pct`/`relative_se_pct`, with its `df`),
    `per_day_rate_change`, `cluster_ratio_difference`.
    """
    _check_one_sided(alpha)
    if not threshold > 0:
        raise ValueError("threshold must be positive")
    if not (math.isfinite(estimate) and math.isfinite(se) and se > 0):
        raise ValueError("estimate must be finite and se positive")
    dist = stats.norm if df is None else stats.t(df)
    p_lower = float(dist.sf((estimate + threshold) / se))
    p_upper = float(dist.cdf((estimate - threshold) / se))
    half = float(dist.isf(alpha)) * se
    p_value = max(p_lower, p_upper)
    return TostResult(
        estimate, threshold, se, p_lower, p_upper, p_value, df, estimate - half, estimate + half,
        alpha, p_value < alpha, "TOST on a normal (or t) interval",
    )  # fmt: skip


def _restricted_mle(p1: float, n1: int, p2: float, n2: int, delta: float) -> tuple[float, float]:
    """MLE of (p1, p2) under p1 - p2 = delta (Farrington & Manning 1990, closed-form cubic root)."""
    if delta == 0:
        pooled = (p1 * n1 + p2 * n2) / (n1 + n2)
        return pooled, pooled
    theta = n2 / n1
    a = 1 + theta
    b = -(1 + theta + p1 + theta * p2 + delta * (theta + 2))
    c = delta**2 + delta * (2 * p1 + theta + 1) + p1 + theta * p2
    d = -p1 * delta * (1 + delta)
    v = b**3 / (27 * a**3) - b * c / (6 * a**2) + d / (2 * a)
    u = math.copysign(math.sqrt(max(b**2 / (9 * a**2) - c / (3 * a), 0.0)), v)
    w = (math.pi + math.acos(max(-1.0, min(1.0, v / u**3)))) / 3 if u != 0 else math.pi / 3
    r1 = min(max(2 * u * math.cos(w) - b / (3 * a), 0.0), 1.0)
    r2 = min(max(r1 - delta, 0.0), 1.0)
    return r1, r2


def score_z(
    successes_a: int, trials_a: int, successes_b: int, trials_b: int, delta: float = 0.0
) -> float:
    """Farrington-Manning score statistic for H0: p_b - p_a = delta (fractions).

    z = (p^_b - p^_a - delta) / sqrt(p~_b(1 - p~_b)/n_b + p~_a(1 - p~_a)/n_a), with p~ the MLEs
    under H0. At delta = 0 this is the pooled two-proportion z-test (uncorrected Pearson).
    """
    successes_a, trials_a = _counts(successes_a, trials_a, "a")
    successes_b, trials_b = _counts(successes_b, trials_b, "b")
    if not -1 < delta < 1:
        raise ValueError("delta must lie strictly between -1 and 1")
    p_a, p_b = successes_a / trials_a, successes_b / trials_b
    r_b, r_a = _restricted_mle(p_b, trials_b, p_a, trials_a, delta)
    variance = r_b * (1 - r_b) / trials_b + r_a * (1 - r_a) / trials_a
    gap = p_b - p_a - delta
    if variance <= 0:
        return 0.0 if gap == 0 else math.copysign(math.inf, gap)
    return gap / math.sqrt(variance)


def tost_proportions(
    successes_a: int,
    trials_a: int,
    successes_b: int,
    trials_b: int,
    threshold_pp: float,
    *,
    alpha: float = 0.05,
    method: Literal["newcombe", "score"] = "newcombe",
) -> TostResult:
    """TOST for a difference in proportions p_b - p_a within +/- `threshold_pp` points.

    `newcombe` (default) inverts Newcombe's interval one side at a time (`_newcombe_tail`), so
    `equivalent` holds exactly when the 1 - 2*alpha Newcombe interval lies inside the margins,
    matching `proportion_difference`. `score` uses the Farrington-Manning score test at each
    margin (`score_z`): p_L = P(Z > z(-delta)), p_U = P(Z < z(+delta)). The reported interval is
    Newcombe's 1 - 2*alpha interval either way. `estimate`, `se` and the interval are in points;
    `se` is the unrestricted Wald standard error, for reference.
    """
    _check_one_sided(alpha)
    if not 0 < threshold_pp < 100:
        raise ValueError("threshold_pp must lie strictly between 0 and 100 points")
    ka, na = _counts(successes_a, trials_a, "a")
    kb, nb = _counts(successes_b, trials_b, "b")
    delta = threshold_pp / 100
    if method == "score":
        p_lower = float(stats.norm.sf(score_z(ka, na, kb, nb, -delta)))
        p_upper = float(stats.norm.cdf(score_z(ka, na, kb, nb, delta)))
        label = "Farrington-Manning score TOST"
    elif method == "newcombe":
        p_lower = _newcombe_tail(ka, na, kb, nb, -delta)
        p_upper = _newcombe_tail(ka, na, kb, nb, delta, complement=True)
        label = "TOST by inverting the Newcombe hybrid score interval"
    else:
        raise ValueError("method must be 'newcombe' or 'score'")
    p_a, p_b = ka / na, kb / nb
    low, high = _newcombe(ka, na, kb, nb, 2 * alpha)
    se = 100 * math.sqrt(p_a * (1 - p_a) / na + p_b * (1 - p_b) / nb)
    p_value = max(p_lower, p_upper)
    return TostResult(
        100 * (p_b - p_a), threshold_pp, se, p_lower, p_upper, p_value, None, 100 * low,
        100 * high, alpha, p_value < alpha, label,
    )  # fmt: skip


# --- 2. Proportions: Newcombe interval with the score test ----------------------------------


@dataclass(frozen=True)
class ProportionDifference:
    """p_b - p_a with Newcombe's hybrid score interval and a p-value that matches it.

    `p_value` inverts the Newcombe interval (the largest alpha at which it still covers 0), so
    `p_value < alpha` exactly when the interval excludes 0: use it beside the interval. `z` and
    `p_value_score` are the pooled score (Pearson) test, for reference; it usually agrees to
    about three decimals (0.308 for the audit's Oct/Nov conversion) but can disagree with the
    interval for small or extreme counts (12/13 vs 54/54: score p = 0.040, interval p = 0.097).
    `score_consistent` says whether it agrees here.
    """

    successes_a: int
    trials_a: int
    successes_b: int
    trials_b: int
    rate_a_pct: float
    rate_b_pct: float
    diff_pp: float
    ci_low_pp: float
    ci_high_pp: float
    relative_pct: float | None
    z: float
    p_value: float
    p_value_score: float
    alpha: float
    score_consistent: bool


def _newcombe(ka: int, na: int, kb: int, nb: int, alpha: float) -> tuple[float, float]:
    """Newcombe (1998) method 10 for p_b - p_a, from Wilson intervals (l, u) of each rate.

    L = d - sqrt((p_b - l_b)^2 + (u_a - p_a)^2),  U = d + sqrt((u_b - p_b)^2 + (p_a - l_a)^2).
    """
    (l_a, l_b), (u_a, u_b) = wilson_bounds(np.array([ka, kb]), np.array([na, nb]), alpha)
    p_a, p_b = ka / na, kb / nb
    d = p_b - p_a
    low = d - math.hypot(p_b - l_b, u_a - p_a)
    high = d + math.hypot(u_b - p_b, p_a - l_a)
    return low, high


def _newcombe_tail(
    ka: int, na: int, kb: int, nb: int, value: float, *, complement: bool = False
) -> float:
    """One-sided p for H1: p_b - p_a > `value`, by inverting the Newcombe interval.

    For d > value it is the one-sided level at which the lower bound reaches `value`; for
    d < value, 1 minus the level at which the upper bound does; 0.5 at d = value. So the
    1 - 2*alpha interval's lower bound exceeds `value` exactly when this p is below alpha.
    `complement=True` returns 1 - p (H1: p_b - p_a < value) without the cancellation of 1 - p.
    """
    d = kb / nb - ka / na
    if d == value:
        return 0.5
    side = 0 if d > value else 1  # the lower bound for d above `value`, else the upper bound

    def gap(z: float) -> float:
        return _newcombe(ka, na, kb, nb, 2 * float(stats.norm.sf(z)))[side] - value

    top = 8.0  # one-sided p ~ 6e-16; beyond this the Wilson bounds lose precision
    if (gap(top) > 0) == (d > value):
        level = float(stats.norm.sf(top))
    else:
        # At z = 0 the Wilson bounds collapse to the rates, so gap(0) = d - value: always the
        # opposite sign to gap(top) here, even when d and value differ only by rounding.
        level = float(stats.norm.sf(optimize.brentq(gap, 0.0, top, xtol=1e-12)))
    if complement:
        return 1 - level if d > value else level
    return level if d > value else 1 - level


def _newcombe_p(ka: int, na: int, kb: int, nb: int) -> float:
    """Two-sided p that inverts the Newcombe interval at 0: 2 min(G(0), 1 - G(0))."""
    tail = _newcombe_tail(ka, na, kb, nb, 0.0)
    return min(1.0, 2 * min(tail, 1 - tail))


def proportion_difference(
    successes_a: int, trials_a: int, successes_b: int, trials_b: int, *, alpha: float = 0.05
) -> ProportionDifference:
    """Difference of two independent proportions, b - a, in percentage points.

    Interval: Newcombe (1998) hybrid score, method 10 (see `_newcombe`); it stays inside
    [-100, 100] and keeps near-nominal coverage for small or extreme counts. p-value: the
    inversion of that interval at 0 (`_newcombe_p`). Reference test: the pooled score z,
    z = (p_b - p_a) / sqrt(p(1 - p)(1/n_a + 1/n_b)) with p = (k_a + k_b)/(n_a + n_b).
    """
    _check_alpha(alpha)
    ka, na = _counts(successes_a, trials_a, "a")
    kb, nb = _counts(successes_b, trials_b, "b")
    p_a, p_b = ka / na, kb / nb
    low, high = _newcombe(ka, na, kb, nb, alpha)
    z = score_z(ka, na, kb, nb)
    p_score = float(2 * stats.norm.sf(abs(z))) if math.isfinite(z) else 0.0
    p_value = _newcombe_p(ka, na, kb, nb)
    excludes = low > 0 or high < 0
    return ProportionDifference(
        ka, na, kb, nb, 100 * p_a, 100 * p_b, 100 * (p_b - p_a), 100 * low, 100 * high,
        100 * (p_b / p_a - 1) if p_a > 0 else None, float(z), p_value, p_score, alpha,
        (p_score < alpha) == excludes,
    )  # fmt: skip


# --- 3. Cluster-robust ratio (delta method) --------------------------------------------------


@dataclass(frozen=True)
class RatioEstimate:
    """A ratio sum(y) / sum(n) with a cluster-robust standard error.

    `se_iid` treats every row as its own cluster; `design_effect` = (se / se_iid)^2. The
    interval uses t with `df` = G - 1 (Cameron & Miller 2015, §VI), which matters with few
    clusters. With few, strongly clustered clusters it still undercovers (88% at G = 12 and 91%
    at G = 30 for Beta(0.5, 3) customer rates, in the tests): treat G < 30 as approximate.
    """

    ratio: float
    se: float
    ci_low: float
    ci_high: float
    numerator: float
    denominator: float
    n_rows: int
    n_clusters: int
    n_dropped: int
    se_iid: float
    design_effect: float | None
    df: int
    alpha: float


@dataclass(frozen=True)
class RatioDifference:
    """R_b - R_a with a cluster-robust standard error that allows clusters to span both groups.

    `statistic` = diff / se is referred to t with `df` = G - 1 (pass `df` to `tost_normal`).
    `relative_pct` = 100 (R_b / R_a - 1) with its interval from the log ratio (delta method).
    """

    a: RatioEstimate
    b: RatioEstimate
    diff: float
    se: float
    ci_low: float
    ci_high: float
    statistic: float
    df: int
    p_value: float
    relative_pct: float | None
    relative_ci_low_pct: float | None
    relative_ci_high_pct: float | None
    n_clusters: int
    alpha: float


def _cluster_codes(cluster: Any, size: int) -> np.ndarray:
    """Integer codes for cluster ids; missing ids (None, NaN, pd.NA) become singleton clusters."""
    if cluster is None:
        return np.arange(size)
    codes, _ = pd.factorize(pd.Series(cluster, dtype=object), use_na_sentinel=True)
    if codes.size != size:
        raise ValueError("cluster must have one id per row")
    missing = codes < 0
    start = int(codes.max()) + 1 if codes.size and not missing.all() else 0
    codes = codes.copy()
    codes[missing] = start + np.arange(int(missing.sum()))
    return codes


def _ratio_rows(y: Any, n: Any) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Finite (y, n) rows and the keep mask; n defaults to one per row."""
    num = to_float_array(y, "y")
    den = np.ones_like(num) if n is None else to_float_array(n, "n")
    if den.size != num.size:
        raise ValueError("y and n must have the same length")
    keep = ~(np.isnan(num) | np.isnan(den))
    if (den[keep] < 0).any():
        raise ValueError("n must be non-negative")
    return num, den, keep


def _clustered_variance(scores: np.ndarray, codes: np.ndarray) -> tuple[float, int]:
    """G/(G-1) * sum_g (sum_{i in g} s_i)^2 and G, for per-row linearized scores s_i."""
    _, inverse = np.unique(codes, return_inverse=True)
    totals = np.bincount(inverse, weights=scores)
    g = totals.size
    if g < 2:
        return math.nan, g
    return float(g / (g - 1) * np.sum(totals**2)), g


def cluster_ratio(
    y: Any, n: Any = None, cluster: Any = None, *, alpha: float = 0.05
) -> RatioEstimate:
    """Ratio estimator R = sum(y) / sum(n) with a cluster-robust (delta-method) standard error.

    Linearization (Taylor; Cochran 1977 §6.4; Cameron & Miller 2015 for the G/(G-1) factor):
    Var(R) = G/(G-1) * sum_g (Y_g - R N_g)^2 / (sum n)^2, with Y_g, N_g the cluster totals. For
    sessions, y is 1 for a converted session and n is 1 (the default), so R is the conversion
    rate and clusters are customers. Rows with a missing cluster id are singleton clusters; rows
    with a missing y or n are dropped (`n_dropped`). Interval: R +/- t_{G-1} * se.
    """
    _check_alpha(alpha)
    num, den, keep = _ratio_rows(y, n)
    codes = _cluster_codes(cluster, num.size)[keep]
    num, den = num[keep], den[keep]
    total_n = float(den.sum())
    if num.size < 2 or total_n <= 0:
        raise InsufficientDataError("a ratio needs at least two rows and a positive denominator")
    ratio = float(num.sum()) / total_n
    scores = (num - ratio * den) / total_n
    variance, g = _clustered_variance(scores, codes)
    if g < 2:
        raise InsufficientDataError("a cluster-robust standard error needs at least two clusters")
    iid_variance, _ = _clustered_variance(scores, np.arange(num.size))
    se, se_iid = math.sqrt(variance), math.sqrt(iid_variance)
    half = float(stats.t.isf(alpha / 2, g - 1)) * se
    return RatioEstimate(
        ratio, se, ratio - half, ratio + half, float(num.sum()), total_n, int(num.size), g,
        int((~keep).sum()), se_iid, variance / iid_variance if iid_variance > 0 else None, g - 1,
        alpha,
    )  # fmt: skip


def cluster_ratio_difference(
    y_a: Any,
    y_b: Any,
    *,
    n_a: Any = None,
    n_b: Any = None,
    cluster_a: Any = None,
    cluster_b: Any = None,
    alpha: float = 0.05,
) -> RatioDifference:
    """R_b - R_a for two ratio estimators, cluster-robust, with clusters allowed in both groups.

    Per-row scores are s_i = (y_i - R_b n_i)/N_b in group b and -(y_i - R_a n_i)/N_a in group a;
    Var(R_b - R_a) = G/(G-1) sum_g (sum_{i in g} s_i)^2 over the union of clusters, so a customer
    seen in both months contributes the covariance. The relative change uses the log ratio:
    s_i = (y_i - R_b n_i)/(R_b N_b) and -(y_i - R_a n_i)/(R_a N_a). Ids are matched across groups
    by value; missing ids are singleton clusters. Test and intervals: t with G - 1 df, G the
    number of clusters in the union.
    """
    _check_alpha(alpha)
    a = cluster_ratio(y_a, n_a, cluster_a, alpha=alpha)
    b = cluster_ratio(y_b, n_b, cluster_b, alpha=alpha)
    num_a, den_a, keep_a = _ratio_rows(y_a, n_a)
    num_b, den_b, keep_b = _ratio_rows(y_b, n_b)
    if cluster_a is not None and cluster_b is not None:  # ids are shared across the groups
        joined = pd.concat(
            [pd.Series(cluster_a, dtype=object), pd.Series(cluster_b, dtype=object)],
            ignore_index=True,
        )
        codes = _cluster_codes(joined, num_a.size + num_b.size)
    else:
        codes_a = _cluster_codes(cluster_a, num_a.size)
        codes_b = _cluster_codes(cluster_b, num_b.size) + int(codes_a.max(initial=-1)) + 1
        codes = np.concatenate([codes_a, codes_b])
    codes = np.concatenate([codes[: num_a.size][keep_a], codes[num_a.size :][keep_b]])
    num_a, den_a, num_b, den_b = num_a[keep_a], den_a[keep_a], num_b[keep_b], den_b[keep_b]
    resid_a = num_a - a.ratio * den_a
    resid_b = num_b - b.ratio * den_b
    scores = np.concatenate([-resid_a / a.denominator, resid_b / b.denominator])
    variance, g = _clustered_variance(scores, codes)
    se = math.sqrt(variance)
    diff = b.ratio - a.ratio
    q = float(stats.t.isf(alpha / 2, g - 1))
    half = q * se
    statistic = _signed_stat(diff, se)
    p_value = float(2 * stats.t.sf(abs(statistic), g - 1))
    rel = rel_low = rel_high = None
    if a.ratio > 0 and b.ratio > 0:
        log_scores = np.concatenate(
            [-resid_a / (a.ratio * a.denominator), resid_b / (b.ratio * b.denominator)]
        )
        log_se = math.sqrt(_clustered_variance(log_scores, codes)[0])
        log_ratio = math.log(b.ratio / a.ratio)
        rel = 100 * math.expm1(log_ratio)
        rel_low = 100 * math.expm1(log_ratio - q * log_se)
        rel_high = 100 * math.expm1(log_ratio + q * log_se)
    return RatioDifference(
        a, b, diff, se, diff - half, diff + half, float(statistic), g - 1, p_value, rel, rel_low,
        rel_high, g, alpha,
    )  # fmt: skip


# --- 3b. Wild cluster bootstrap for a difference in means across few clusters ---------------

WILD_N_BOOT = 9999
WILD_WEBB_BELOW = 10  # fewer clusters than this: six-point weights (2^G Rademacher draws are few)
_WEBB = np.array([-math.sqrt(1.5), -1.0, -math.sqrt(0.5), math.sqrt(0.5), 1.0, math.sqrt(1.5)])


@dataclass(frozen=True)
class WildClusterBootstrap:
    """Wild cluster bootstrap-t for a difference in means (post minus pre) across clusters.

    `estimate` and `se` are the analytic difference and its Welch standard error, `t_stat` their
    ratio. `p_value` is the null-imposed bootstrap p-value of `t_stat` (floored at 1 / (B + 1)) and
    `ci_low`/`ci_high` the set of differences that bootstrap does not reject (p >= `alpha`) (test
    inversion), so the interval excludes 0 exactly when `p_value < alpha`.
    """

    estimate: float
    se: float
    t_stat: float
    p_value: float
    ci_low: float
    ci_high: float
    alpha: float
    n_clusters: int
    n_boot: int
    weights: Literal["rademacher", "webb"]
    seed: int


def _wild_weights(g: int, n_boot: int, seed: int, weights: str | None) -> tuple[np.ndarray, str]:
    kind = weights or ("webb" if g < WILD_WEBB_BELOW else "rademacher")
    if kind not in ("rademacher", "webb"):
        raise ValueError("weights must be 'rademacher' or 'webb'")
    rng = np.random.default_rng(seed)
    if kind == "webb":
        return _WEBB[rng.integers(0, 6, size=(n_boot, g))], kind
    return rng.choice([-1.0, 1.0], size=(n_boot, g)), kind


def _welch_t_rows(y: np.ndarray, post: np.ndarray) -> np.ndarray:
    """Welch t of (mean over post columns - mean over the others) for every row of `y`."""
    b, a = y[:, post], y[:, ~post]
    se2 = b.var(axis=1, ddof=1) / b.shape[1] + a.var(axis=1, ddof=1) / a.shape[1]
    diff = b.mean(axis=1) - a.mean(axis=1)
    with np.errstate(divide="ignore", invalid="ignore"):
        t = diff / np.sqrt(se2)
    return np.where(se2 > 0, t, np.where(diff == 0, 0.0, np.copysign(np.inf, diff)))


def _wild_null_t(y: np.ndarray, post: np.ndarray, theta: float, w: np.ndarray) -> np.ndarray:
    """Bootstrap t statistics when the true difference is `theta` (null imposed): residuals of
    y - theta * post around its grand mean, multiplied by the weights `w` (B x G)."""
    y0 = y - theta * post
    centre = float(y0.mean())
    return _welch_t_rows(centre + w * (y0 - centre), post)


def _wild_p(y: np.ndarray, post: np.ndarray, theta: float, t_obs: float, w: np.ndarray) -> float:
    """Two-sided null-imposed wild p-value of `t_obs` for H0: difference = theta, floored at
    1 / (B + 1)."""
    t_star = _wild_null_t(y[None, :], post, theta, w)
    return (int(np.sum(np.abs(t_star) >= abs(t_obs) - 1e-12)) + 1) / (w.shape[0] + 1)


def wild_cluster_bootstrap_diff(
    y: Any,
    post: Any,
    *,
    alpha: float = 0.05,
    n_boot: int = WILD_N_BOOT,
    seed: int = SEED,
    weights: Literal["rademacher", "webb"] | None = None,
) -> WildClusterBootstrap:
    """Wild cluster bootstrap-t (Cameron, Gelbach and Miller 2008) for mean(post) - mean(pre).

    `y` holds one value per cluster (for the weekly DiD: the treated-minus-control gap of a
    relative week) and `post` flags the clusters after the event. The statistic is the Welch t,
    and every replicate is `mean + w_g * residual_g` with the residuals taken under the null
    (the grand mean of `y - theta * post`), with `w` Rademacher, or the
    six-point distribution of Webb (2014) with fewer than `WILD_WEBB_BELOW` clusters, where
    Rademacher offers only 2^G distinct draws. p-value = share of |t*| at least |t|, floored at
    1 / (B + 1). The interval inverts the same test: the differences theta whose p-value
    is at least `alpha` (bisection outward from the estimate, the weights fixed so the p-value is a
    deterministic function of theta). Draws come from a `numpy` Generator seeded with `seed`.
    Raises InsufficientDataError with fewer than two clusters on either side or no variation.
    """
    _check_alpha(alpha)
    values = to_float_array(y, "y")
    flag = np.asarray(post, dtype=bool)
    if flag.size != values.size:
        raise ValueError("y and post must have one entry per cluster")
    if n_boot < 99:
        raise ValueError("n_boot must be at least 99")
    if int(flag.sum()) < 2 or int((~flag).sum()) < 2:
        raise InsufficientDataError("the wild bootstrap needs two clusters on each side")
    se2 = values[flag].var(ddof=1) / flag.sum() + values[~flag].var(ddof=1) / (~flag).sum()
    if not se2 > 0:
        raise InsufficientDataError("the clusters do not vary, so the standard error is zero")
    se = math.sqrt(se2)
    estimate = float(values[flag].mean() - values[~flag].mean())
    w, kind = _wild_weights(values.size, n_boot, seed, weights)

    def p_at(theta: float) -> float:
        return _wild_p(values, flag, theta, (estimate - theta) / se, w)

    def edge(sign: float) -> float:
        reach = 2.0 * se
        for _ in range(60):  # p -> 0 far out; bound the search anyway
            if p_at(estimate + sign * reach) < alpha:
                break
            reach *= 2.0
        inside, outside = 0.0, reach
        for _ in range(50):
            mid = 0.5 * (inside + outside)
            if p_at(estimate + sign * mid) >= alpha:
                inside = mid
            else:
                outside = mid
        return estimate + sign * outside

    return WildClusterBootstrap(
        estimate, se, estimate / se, p_at(0.0), edge(-1.0), edge(1.0), alpha, int(values.size),
        n_boot, kind, seed,
    )  # fmt: skip


def wild_cluster_tost_p(
    y: Any,
    post: Any,
    threshold: float,
    *,
    n_boot: int = WILD_N_BOOT,
    seed: int = SEED,
    weights: Literal["rademacher", "webb"] | None = None,
) -> float:
    """TOST p-value for |mean(post) - mean(pre)| < `threshold` from the same wild bootstrap.

    Inverts the same symmetric |t| test as the interval of `wild_cluster_bootstrap_diff` (pass
    the same `n_boot`, `seed`, `weights`), at each margin theta = -threshold and +threshold: half
    its p-value when the estimate is on the inner side of that margin, else one minus that, and
    the larger of the two. So `p < alpha / 2` exactly when the 1 - alpha interval lies inside
    +/- threshold (API.md Wave 5 pin 1), up to the draws' discreteness.
    """
    if not threshold > 0:
        raise ValueError("threshold must be positive")
    values = to_float_array(y, "y")
    flag = np.asarray(post, dtype=bool)
    if int(flag.sum()) < 2 or int((~flag).sum()) < 2:
        raise InsufficientDataError("the wild bootstrap needs two clusters on each side")
    se2 = values[flag].var(ddof=1) / flag.sum() + values[~flag].var(ddof=1) / (~flag).sum()
    if not se2 > 0:
        raise InsufficientDataError("the clusters do not vary, so the standard error is zero")
    se = math.sqrt(se2)
    estimate = float(values[flag].mean() - values[~flag].mean())
    w, _ = _wild_weights(values.size, n_boot, seed, weights)

    def one_sided(margin: float, inner: bool) -> float:
        half = 0.5 * _wild_p(values, flag, margin, (estimate - margin) / se, w)
        return half if inner else 1.0 - half

    low = one_sided(-threshold, estimate > -threshold)
    high = one_sided(threshold, estimate < threshold)
    return float(max(low, high))


# --- 4. Bootstrap intervals for heavy-tailed means and quantiles -----------------------------

N_BOOT = 4000
_CHUNK_CELLS = 2_000_000  # resampled values held in memory at once


@dataclass(frozen=True)
class BootstrapInterval:
    """A bootstrap interval for a statistic (or a difference b - a).

    `se` is the standard deviation of the bootstrap replicates. `p_value` (differences only) is
    the achieved significance level of the same interval (Efron & Tibshirani 1993, §15.4): the
    largest alpha whose interval still covers 0, so `p_value < alpha` exactly when the interval
    excludes 0, up to Monte Carlo quantile interpolation. It cannot go below `p_floor`.
    `bias_z0` and `acceleration` are the BCa constants (None for percentile intervals). With a
    `threshold`, `tost_p` is the TOST p of the same interval inverted at +/- threshold, so
    `tost_p < alpha/2` exactly when the 1 - alpha interval lies inside +/- threshold (API.md
    Wave 5 pin 1), again up to quantile interpolation and floored at `p_floor`.
    """

    estimate: float
    ci_low: float
    ci_high: float
    se: float
    method: Literal["bca", "percentile"]
    n_boot: int
    bias_z0: float | None
    acceleration: float | None
    p_value: float | None
    p_floor: float
    alpha: float
    seed: int
    threshold: float | None = None
    tost_p: float | None = None


def _resampled(
    values: np.ndarray, n_boot: int, rng: np.random.Generator, reduce: Callable
) -> np.ndarray:
    """`reduce` applied along axis 1 to n_boot resamples (with replacement) of `values`."""
    out = np.empty(n_boot)
    chunk = max(1, _CHUNK_CELLS // values.size)
    for start in range(0, n_boot, chunk):
        stop = min(n_boot, start + chunk)
        index = rng.integers(0, values.size, (stop - start, values.size))
        out[start:stop] = reduce(values[index], axis=1)
    return out


def _bca_constants(theta: float, boot: np.ndarray, influence: np.ndarray) -> tuple[float, float]:
    """Bias correction z0 = Phi^-1(#{theta* < theta} / B) (ties count half) and acceleration.

    a = sum U^3 / (6 (sum U^2)^1.5), with U = mean(jackknife) - jackknife values (Efron 1987);
    for two samples each sample's U is scaled by (n_j - 1) / n_j, an empirical-influence
    approximation, and the two are pooled, as in scipy.stats.bootstrap.
    """
    b = boot.size
    share = (np.sum(boot < theta) + 0.5 * np.sum(boot == theta)) / b
    z0 = float(stats.norm.ppf(min(max(share, 0.5 / b), 1 - 0.5 / b)))
    squares = float(np.sum(influence**2))
    accel = float(np.sum(influence**3) / (6 * squares**1.5)) if squares > 0 else 0.0
    return z0, accel


def _bca_level(z0: float, accel: float, z: float) -> float:
    """Adjusted percentile Phi(z0 + (z0 + z) / (1 - a (z0 + z)))."""
    shifted = z0 + z
    if 1 - accel * shifted <= 0:  # past the pole of the BCa map: the extreme replicate
        return 1.0 if shifted > 0 else 0.0
    return float(stats.norm.cdf(z0 + shifted / (1 - accel * shifted)))


def _below(boot: np.ndarray, value: float) -> float:
    """F*(value): share of replicates below `value`, ties counted half."""
    return float((np.sum(boot < value) + 0.5 * np.sum(boot == value)) / boot.size)


def _bca_tail(boot: np.ndarray, z0: float, accel: float, value: float) -> float:
    """One-sided p for H1: theta > value, inverting the BCa lower bound (Efron & Tibshirani §15.4).

    The bound reaches `value` at the level q = F*(value); solving Phi^-1(q) = z0 +
    (z0 + z)/(1 - a(z0 + z)) gives z0 + z = w / (1 + a w), w = Phi^-1(q) - z0, and p = Phi(z).
    """
    q = min(max(_below(boot, value), 0.5 / boot.size), 1 - 0.5 / boot.size)
    w = float(stats.norm.ppf(q)) - z0
    if 1 + accel * w <= 0:
        return 0.0 if w < 0 else 1.0
    return float(stats.norm.cdf(w / (1 + accel * w) - z0))


def _two_sided_and_tost(
    tail: Callable[[float], float], floor: float, threshold: float | None
) -> tuple[float, float | None]:
    """p = 2 min(G(0), 1 - G(0)) and TOST p = max(G(-delta), 1 - G(delta)), both floored."""
    g0 = tail(0.0)
    p_value = max(floor, min(1.0, 2 * min(g0, 1 - g0)))
    if threshold is None:
        return p_value, None
    if not threshold > 0:
        raise ValueError("threshold must be positive")
    return p_value, max(floor, tail(-threshold), 1 - tail(threshold))


def _bca_interval(
    theta: float,
    boot: np.ndarray,
    influence: np.ndarray,
    alpha: float,
    seed: int,
    null: bool,
    threshold: float | None = None,
) -> BootstrapInterval:
    z0, accel = _bca_constants(theta, boot, influence)
    z = _z(alpha)
    low, high = np.quantile(boot, [_bca_level(z0, accel, -z), _bca_level(z0, accel, z)])
    p_value = tost_p = None
    floor = 1 / boot.size
    if null:
        p_value, tost_p = _two_sided_and_tost(
            lambda v: _bca_tail(boot, z0, accel, v), floor, threshold
        )
    return BootstrapInterval(
        theta, float(low), float(high), float(boot.std(ddof=1)), "bca", boot.size, z0, accel,
        p_value, floor, alpha, seed, threshold, tost_p,
    )  # fmt: skip


def _check_boot(n_boot: int, alpha: float) -> None:
    _check_alpha(alpha)
    if n_boot < 100:
        raise ValueError("n_boot must be at least 100")


def bca_mean(
    values: Any, *, n_boot: int = N_BOOT, alpha: float = 0.05, seed: int = SEED
) -> BootstrapInterval:
    """BCa bootstrap interval for a mean (Efron 1987; Efron & Tibshirani 1993, ch. 14).

    Suited to heavy-tailed money: the bias and acceleration constants correct the skewed sampling
    distribution of the mean that a t-interval ignores. Jackknife values in closed form,
    theta_(i) = (sum x - x_i) / (n - 1).
    """
    _check_boot(n_boot, alpha)
    x = finite_values(values, "values", 3)
    rng = np.random.default_rng(seed)
    boot = _resampled(x, n_boot, rng, np.mean)
    jack = (x.sum() - x) / (x.size - 1)
    return _bca_interval(float(x.mean()), boot, jack.mean() - jack, alpha, seed, null=False)


def bca_mean_difference(
    a: Any,
    b: Any,
    *,
    threshold: float | None = None,
    n_boot: int = N_BOOT,
    alpha: float = 0.05,
    seed: int = SEED,
) -> BootstrapInterval:
    """BCa interval and matching p-value (and TOST p with a `threshold`) for mean(b) - mean(a).

    Each group is resampled separately.
    The acceleration pools the jackknife influence values of both samples: deleting a_i gives
    mean(b) - (sum a - a_i)/(n_a - 1), deleting b_j gives (sum b - b_j)/(n_b - 1) - mean(a).
    """
    _check_boot(n_boot, alpha)
    x, y = finite_values(a, "a", 3), finite_values(b, "b", 3)
    rng = np.random.default_rng(seed)
    boot = _resampled(y, n_boot, rng, np.mean) - _resampled(x, n_boot, rng, np.mean)
    jack_a = y.mean() - (x.sum() - x) / (x.size - 1)
    jack_b = (y.sum() - y) / (y.size - 1) - x.mean()
    influence = np.r_[
        (jack_a.mean() - jack_a) * (x.size - 1) / x.size,
        (jack_b.mean() - jack_b) * (y.size - 1) / y.size,
    ]
    theta = float(y.mean() - x.mean())
    return _bca_interval(theta, boot, influence, alpha, seed, null=True, threshold=threshold)


def quantile_difference(
    a: Any,
    b: Any,
    q: float = 0.5,
    *,
    threshold: float | None = None,
    n_boot: int = N_BOOT,
    alpha: float = 0.05,
    seed: int = SEED,
) -> BootstrapInterval:
    """Quantile(b, q) - quantile(a, q) (the median by default) with a percentile bootstrap.

    Percentile rather than BCa: the jackknife is unreliable for quantiles (Efron & Tibshirani
    1993, §11.6). The percentile lower bound reaches v at one-sided level F*(v), so
    p = 2 min(F*(0), 1 - F*(0)) and, with a `threshold`, TOST p = max(F*(-d), 1 - F*(d)), floored
    at 1/n_boot. Quantiles use numpy's default (linear) definition.
    """
    _check_boot(n_boot, alpha)
    if not 0 < q < 1:
        raise ValueError("q must be strictly between 0 and 1")
    x, y = finite_values(a, "a", 3), finite_values(b, "b", 3)
    rng = np.random.default_rng(seed)

    def reduce(v, axis):
        return np.quantile(v, q, axis=axis)

    boot = _resampled(y, n_boot, rng, reduce) - _resampled(x, n_boot, rng, reduce)
    low, high = _percentile_ci(boot, alpha)
    floor = 1 / n_boot
    p_value, tost_p = _two_sided_and_tost(lambda v: _below(boot, v), floor, threshold)
    theta = float(np.quantile(y, q) - np.quantile(x, q))
    return BootstrapInterval(
        theta, float(low), float(high), float(boot.std(ddof=1)), "percentile", n_boot, None,
        None, p_value, floor, alpha, seed, threshold, tost_p,
    )  # fmt: skip


# --- 5. Power, minimum detectable effect and sample size -------------------------------------

TARGET_POWER = 0.8


@dataclass(frozen=True)
class MdeResult:
    """Minimum detectable effect at `power` for a two-sided test at `alpha`.

    For proportions all effects are in percentage points and `baseline` is a fraction; the
    increase and decrease differ because the variance depends on the rate. `mde` is the larger
    of the two, so either direction is detectable (`direction` "either"). Near 0% or 100% only
    one direction may be detectable at all: then the other is None, `mde` is the detectable one
    and `direction` names it; with neither, `mde` and `direction` are None. For means the effect
    is symmetric and in metric units. `relative_pct` = 100 * mde / baseline (None without a
    baseline or an mde). Every float is finite.
    """

    kind: Literal["proportion", "mean"]
    method: str
    baseline: float | None
    n_a: float
    n_b: float
    alpha: float
    power: float
    mde: float | None
    mde_increase: float | None
    mde_decrease: float | None
    direction: Literal["either", "increase", "decrease"] | None
    relative_pct: float | None


def _check_power(alpha: float, power: float) -> None:
    _check_alpha(alpha)
    if not alpha < power < 1:
        raise ValueError("power must lie between alpha and 1")


def _two_sided_power(gap: float, se_null: float, se_alt: float, alpha: float) -> float:
    """P(|d| > z se_null) with d ~ N(gap, se_alt^2): both rejection tails (Fleiss 1981)."""
    z = _z(alpha)
    return float(
        stats.norm.cdf((gap - z * se_null) / se_alt) + stats.norm.cdf((-gap - z * se_null) / se_alt)
    )


def _check_baseline(baseline: float) -> None:
    if not 0 < baseline < 1:
        raise ValueError("baseline must be a rate strictly between 0 and 1")


def proportion_power(
    baseline: float, effect_pp: float, n_a: float, n_b: float, *, alpha: float = 0.05
) -> float:
    """Power of the pooled two-proportion z-test to detect p_b = baseline + effect.

    Normal approximation with the pooled variance under H0 and the unpooled variance under H1
    (Fleiss, Levin & Paik 2003, §4.2; statsmodels `power_proportions_2indep`):
    power = Phi((|d| - z se0) / se1) + Phi((-|d| - z se0) / se1).
    """
    _check_alpha(alpha)
    _check_baseline(baseline)
    if n_a <= 0 or n_b <= 0:
        raise ValueError("group sizes must be positive")
    p_a, p_b = baseline, baseline + effect_pp / 100
    if not 0 < p_b < 1:
        raise ValueError("baseline + effect must stay strictly between 0 and 1")
    pooled = (n_a * p_a + n_b * p_b) / (n_a + n_b)
    se0 = math.sqrt(pooled * (1 - pooled) * (1 / n_a + 1 / n_b))
    se1 = math.sqrt(p_a * (1 - p_a) / n_a + p_b * (1 - p_b) / n_b)
    return _two_sided_power(p_b - p_a, se0, se1, alpha)


def proportion_mde(
    baseline: float,
    n_a: float,
    n_b: float,
    *,
    alpha: float = 0.05,
    power: float = TARGET_POWER,
) -> MdeResult:
    """Smallest increase and decrease (pp) that `proportion_power` detects with `power`.

    Each is the root in the effect of proportion_power(effect) = power (Brent's method).
    """
    _check_power(alpha, power)
    _check_baseline(baseline)

    def solve(sign: int) -> float | None:
        room = (1 - baseline if sign > 0 else baseline) * 100 - 1e-9

        def gap(e: float) -> float:
            return proportion_power(baseline, sign * e, n_a, n_b, alpha=alpha) - power

        if gap(room) < 0:
            return None  # even the largest possible change in this direction is not detectable
        return optimize.brentq(gap, 1e-9, room, xtol=1e-12)

    up, down = solve(1), solve(-1)
    found = [v for v in (up, down) if v is not None]
    mde = max(found) if found else None
    direction = (
        None if mde is None else "either" if len(found) == 2 else "increase" if up else "decrease"
    )
    return MdeResult(
        "proportion", "pooled-null / unpooled-alternative normal approximation (Fleiss)",
        baseline, n_a, n_b, alpha, power, mde, up, down, direction,
        None if mde is None else mde / baseline,
    )  # fmt: skip


def mean_power(
    effect: float,
    sd_a: float,
    n_a: float,
    n_b: float,
    *,
    sd_b: float | None = None,
    alpha: float = 0.05,
) -> float:
    """Power of a two-sided test of a difference in means (normal approximation, Welch SE).

    se = sqrt(sd_a^2 / n_a + sd_b^2 / n_b); power = Phi(|d|/se - z) + Phi(-|d|/se - z). For
    heavy-tailed money the sd should come from the same population the test will use.
    """
    _check_alpha(alpha)
    sd_b = sd_a if sd_b is None else sd_b
    if sd_a <= 0 or sd_b <= 0 or n_a <= 0 or n_b <= 0:
        raise ValueError("standard deviations and group sizes must be positive")
    se = math.sqrt(sd_a**2 / n_a + sd_b**2 / n_b)
    return _two_sided_power(effect, se, se, alpha)


def mean_mde(
    sd_a: float,
    n_a: float,
    n_b: float,
    *,
    sd_b: float | None = None,
    baseline: float | None = None,
    alpha: float = 0.05,
    power: float = TARGET_POWER,
) -> MdeResult:
    """Smallest difference in means detected with `power` (root of `mean_power`)."""
    _check_power(alpha, power)
    sd_b = sd_a if sd_b is None else sd_b
    if sd_a <= 0 or sd_b <= 0 or n_a <= 0 or n_b <= 0:
        raise ValueError("standard deviations and group sizes must be positive")
    se = math.sqrt(sd_a**2 / n_a + sd_b**2 / n_b)

    def gap(e: float) -> float:
        return mean_power(e, sd_a, n_a, n_b, sd_b=sd_b, alpha=alpha) - power

    mde = optimize.brentq(gap, 1e-12 * se, 20 * se, xtol=1e-12 * se)
    relative = 100 * mde / abs(baseline) if baseline else None
    return MdeResult(
        "mean", "normal approximation with the Welch standard error", baseline, n_a, n_b,
        alpha, power, mde, mde, mde, "either", relative,
    )  # fmt: skip


def sample_size(power_at_n: Callable[[float], float], *, power: float = TARGET_POWER) -> int:
    """Smallest whole n (at least 1) with power_at_n(n) >= power.

    The callable sets the design, e.g. `sample_size(lambda n: proportion_power(0.13, 1.0, n, n))`
    for equal groups, or `lambda n: mean_power(5, 40, n, 2 * n)` for twice as many in b.
    """
    if not 0 < power < 1:
        raise ValueError("power must lie between 0 and 1")
    if power_at_n(1.0) >= power:
        return 1
    high = 2.0
    while power_at_n(high) < power:
        high *= 2
        if high > 1e12:
            raise ValueError("the effect is too small to reach this power")
    root = optimize.brentq(lambda n: power_at_n(n) - power, 1.0, high, xtol=1e-6)
    n = math.ceil(root - 1e-9)
    while power_at_n(n) < power:
        n += 1
    while n > 1 and power_at_n(n - 1) >= power:
        n -= 1
    return n


def mde_sentence(
    result: MdeResult, *, comparison: str = "this comparison", unit: Unit | None = None
) -> str:
    """Plain-language MDE (API.md Wave 5 pin, `mde_text`): "At this volume a monthly comparison
    can reliably detect changes of 2.04 pp (about 15.7%)." `unit` formats a mean MDE ("usd"
    adds the dollar sign). "Reliably" means at `result.power`; another power is spelled out.
    When only one direction is detectable the sentence says "increases" or "decreases"."""
    if result.mde is None:
        return f"At this volume {comparison} cannot reliably detect any change."
    changes = {"either": "changes", "increase": "increases", "decrease": "decreases"}[
        result.direction or "either"
    ]
    amount = (
        f"{format_number(result.mde)} pp"
        if result.kind == "proportion"
        else format_number(result.mde, unit)
    )
    relative = (
        f" (about {format_number(result.relative_pct)}%)" if result.relative_pct is not None else ""
    )
    power = "" if result.power == TARGET_POWER else f" ({100 * result.power:g}% power)"
    return (
        f"At this volume {comparison} can reliably{power} detect {changes} of {amount}{relative}."
    )


# --- 6. Per-day normalization of flow totals -------------------------------------------------


@dataclass(frozen=True)
class PerDayChange:
    """Change in the per-day level of a flow metric (sessions, orders, revenue), b - a.

    `per_day_a`/`per_day_b` are always total / calendar days, and `raw_relative_pct` =
    100 (per_day_b / per_day_a - 1) is API.md Wave 5 pin 2's flow estimate. The tested estimand
    is `diff_per_day` = level_b - level_a: the plain per-day means, or with weekday adjustment
    the weekday-balanced levels, which can differ from the raw ratio (a different estimand: say
    which one a verdict uses). `relative_pct` = 100 diff / level_a with a delta-method interval
    and standard error `relative_se_pct` (for `tost_normal`). `total_change_pct` is the census
    change in the totals (no interval: every day was observed).
    """

    method: str
    days_a: int
    days_b: int
    total_a: float
    total_b: float
    per_day_a: float
    per_day_b: float
    raw_relative_pct: float | None
    level_a: float
    level_b: float
    diff_per_day: float
    se: float
    ci_low: float
    ci_high: float
    statistic: float
    df: float | None
    p_value: float
    relative_pct: float | None
    relative_ci_low_pct: float | None
    relative_ci_high_pct: float | None
    relative_se_pct: float | None
    total_change_pct: float | None
    dow_adjusted: bool
    alpha: float


def _relative(diff: float, base: float, var_diff: float, var_base: float, cov: float, q: float):
    """100 * diff / base with a delta-method interval and SE (base > 0), else Nones.

    Var(D/B) ~ (Var D - 2 (D/B) Cov(D, B) + (D/B)^2 Var B) / B^2.
    """
    if base <= 0:
        return None, None, None, None
    ratio = diff / base
    se = math.sqrt(max((var_diff - 2 * ratio * cov + ratio**2 * var_base) / base**2, 0.0))
    return 100 * ratio, 100 * (ratio - q * se), 100 * (ratio + q * se), 100 * se


def _raw_relative(total_a: float, days_a: int, total_b: float, days_b: int) -> float | None:
    return 100 * ((total_b / days_b) / (total_a / days_a) - 1) if total_a > 0 else None


def per_day_rate_change(
    total_a: float, days_a: int, total_b: float, days_b: int, *, alpha: float = 0.05
) -> PerDayChange:
    """Per-day change from totals only, as Poisson rates (counts such as sessions or orders).

    lambda = total / days; z = (lambda_b - lambda_a) / sqrt(lambda_a/days_a + lambda_b/days_b)
    (Wald test for a difference of Poisson rates). It ignores day-to-day overdispersion such as
    day-of-week swings, so prefer `per_day_change` when the daily series is available.
    """
    _check_alpha(alpha)
    if days_a < 1 or days_b < 1:
        raise InsufficientDataError("each period needs at least one day")
    if total_a < 0 or total_b < 0:
        raise ValueError("totals must be non-negative")
    rate_a, rate_b = total_a / days_a, total_b / days_b
    var_a, var_b = rate_a / days_a, rate_b / days_b
    se = math.sqrt(var_a + var_b)
    diff = rate_b - rate_a
    z = _signed_stat(diff, se)
    q = _z(alpha)
    rel = _relative(diff, rate_a, var_a + var_b, var_a, -var_a, q)
    return PerDayChange(
        "Poisson rate difference (Wald)", days_a, days_b, float(total_a), float(total_b), rate_a,
        rate_b, _raw_relative(total_a, days_a, total_b, days_b), rate_a, rate_b, diff, se,
        diff - q * se, diff + q * se, z, None, float(2 * stats.norm.sf(abs(z))), *rel,
        100 * (total_b / total_a - 1) if total_a > 0 else None, False, alpha,
    )  # fmt: skip


def per_day_change(
    daily_a: Any,
    daily_b: Any,
    *,
    dates_a: Any = None,
    dates_b: Any = None,
    alpha: float = 0.05,
) -> PerDayChange:
    """Per-day change of a flow metric from its daily series, day-of-week aware when dated.

    With dates covering all seven weekdays in both periods, fits OLS
    y_t = b0 + b1 [t in b] + sum_d g_d [weekday(t) = d] + e_t; b1 is the per-day change at equal
    weekday weights, so Oct's five Fridays and Nov's five Mondays do not masquerade as a change.
    The baseline for the percent change is period a's weekday-balanced level b0 + mean_d(g_d).
    Without dates (or with a missing weekday) it falls back to Welch's t on the daily values.
    Both treat days as independent: autocorrelation across days makes the interval too narrow.
    """
    _check_alpha(alpha)
    a, b = to_float_array(daily_a, "daily_a"), to_float_array(daily_b, "daily_b")
    if np.isnan(a).any() or np.isnan(b).any():
        raise ValueError("daily series must be complete: a missing day is not a zero")
    if a.size < 2 or b.size < 2:
        raise InsufficientDataError("each period needs at least two days")
    total_a, total_b = float(a.sum()), float(b.sum())
    total_pct = 100 * (total_b / total_a - 1) if total_a > 0 else None
    weekdays = None
    if dates_a is not None and dates_b is not None:
        wa = pd.DatetimeIndex(pd.to_datetime(dates_a)).day_of_week.to_numpy()
        wb = pd.DatetimeIndex(pd.to_datetime(dates_b)).day_of_week.to_numpy()
        if wa.size != a.size or wb.size != b.size:
            raise ValueError("dates must have one entry per day")
        if len(set(wa)) == 7 and len(set(wb)) == 7:
            weekdays = np.r_[wa, wb]
    scale = float(np.max(np.abs(np.r_[a, b])))
    if weekdays is None:
        diff, se, df = _welch(a, b)
        diff, se = _snap(diff, se, scale)
        q = float(stats.t.isf(alpha / 2, df))
        var_a = a.var(ddof=1) / a.size
        stat = _signed_stat(diff, se)
        p_value = float(2 * stats.t.sf(abs(stat), df))
        rel = _relative(diff, float(a.mean()), se**2, var_a, -var_a, q)
        mean_a, mean_b = float(a.mean()), float(b.mean())
        return PerDayChange(
            "Welch t-test on daily values", a.size, b.size, total_a, total_b, mean_a, mean_b,
            _raw_relative(total_a, a.size, total_b, b.size), mean_a, mean_b, diff, se,
            diff - q * se, diff + q * se, stat, df, p_value, *rel, total_pct, False, alpha,
        )  # fmt: skip
    y = np.r_[a, b]
    design = np.column_stack(
        [np.ones(y.size), np.r_[np.zeros(a.size), np.ones(b.size)]]
        + [(weekdays == d).astype(float) for d in range(1, 7)]
    )
    coef, *_ = np.linalg.lstsq(design, y, rcond=None)
    resid = y - design @ coef
    df = float(y.size - design.shape[1])
    if df < 1:
        raise InsufficientDataError("too few days to adjust for the day of week")
    cov = float(resid @ resid) / df * np.linalg.inv(design.T @ design)
    diff, se = _snap(float(coef[1]), math.sqrt(cov[1, 1]), scale)
    q = float(stats.t.isf(alpha / 2, df))
    # Weekday-balanced level of period a: c'beta with c = (1, 0, 1/7, ..., 1/7).
    c = np.r_[1.0, 0.0, np.full(6, 1 / 7)]
    base = float(c @ coef)
    rel = _relative(diff, base, cov[1, 1], float(c @ cov @ c), float(cov[1] @ c), q)
    stat = _signed_stat(diff, se)
    p_value = float(2 * stats.t.sf(abs(stat), df))
    return PerDayChange(
        "OLS with day-of-week effects", a.size, b.size, total_a, total_b, total_a / a.size,
        total_b / b.size, _raw_relative(total_a, a.size, total_b, b.size), base, base + diff,
        diff, se, diff - q * se, diff + q * se, stat, df, p_value, *rel, total_pct, True, alpha,
    )  # fmt: skip


# --- 7. Revenue bridge ------------------------------------------------------------------------

MAX_INVALID_SHARE = 0.01  # resamples whose totals cannot be logged, at most

BridgeName = Literal["calendar_days", "traffic_per_day", "conversion", "aov", "margin_pct"]


@dataclass(frozen=True)
class BridgeComponent:
    """One factor of the revenue bridge (API.md Wave 5 pin 3 step ids).

    `value_*` is the factor itself (days, sessions per day, conversion and margin as fractions,
    AOV in currency); pin 3's `previous`/`current` show conversion and margin in percent, so
    multiply those two by 100. `log_change` and its interval are on the log scale, `pct_*` read
    them as percent changes, and `effect_usd` (with `usd_ci_*`) allocates the change in the
    total by the log mean (LMDI): effect_usd = L(total_b, total_a) * log_change.
    """

    name: BridgeName
    value_a: float
    value_b: float
    log_change: float
    ci_low: float | None
    ci_high: float | None
    pct_change: float
    pct_ci_low: float | None
    pct_ci_high: float | None
    effect_usd: float
    usd_ci_low: float | None
    usd_ci_high: float | None
    share_of_total: float | None


@dataclass(frozen=True)
class RevenueBridge:
    """log(total_b / total_a) split into days x traffic/day x conversion x AOV (x margin).

    The component log changes add up to `total_log_change` exactly, in the point estimate and in
    every bootstrap replicate, and the `effect_usd` add up to `total_usd`. `calendar_days` has no
    interval: the calendar is not sampled. `target` is "revenue", or "net_profit" when daily
    profit was given (then a `margin_pct` step, profit / revenue, closes the bridge).
    """

    target: Literal["revenue", "net_profit"]
    total_a: float
    total_b: float
    total_usd: float
    total_log_change: float
    total_ci_low: float
    total_ci_high: float
    total_pct_change: float
    components: tuple[BridgeComponent, ...]
    n_boot: int
    alpha: float
    seed: int


def _log_mean(a: float, b: float) -> float:
    """L(a, b) = (a - b) / (ln a - ln b), L(a, a) = a (Ang 2005, LMDI)."""
    return a if math.isclose(a, b, rel_tol=1e-12) else (a - b) / (math.log(a) - math.log(b))


def _bridge_logs(rows: tuple[np.ndarray, ...], days: int) -> list[np.ndarray]:
    """Log factors from daily arrays (days on the last axis): traffic, conversion, AOV, margin."""
    sums = [v.sum(-1) for v in rows]
    s, o, r = sums[:3]
    with np.errstate(divide="ignore", invalid="ignore"):
        logs = [np.log(s / days), np.log(o / s), np.log(r / o)]
        if len(sums) == 4:
            logs.append(np.log(sums[3] / r))
    return logs


def revenue_bridge(
    sessions_a: Any,
    orders_a: Any,
    revenue_a: Any,
    sessions_b: Any,
    orders_b: Any,
    revenue_b: Any,
    *,
    profit_a: Any = None,
    profit_b: Any = None,
    n_boot: int = 2000,
    alpha: float = 0.05,
    seed: int = SEED,
) -> RevenueBridge:
    """Log decomposition of a revenue (or net profit) change, with day-bootstrap intervals.

    Revenue = days x (sessions/day) x (orders/sessions) x (revenue/orders), so
    dlog Revenue = dlog days + dlog traffic/day + dlog conversion + dlog AOV exactly; with daily
    `profit_*`, net profit = revenue x (profit/revenue) adds a margin step. Inputs are daily
    totals (one entry per day, per period). Days are resampled with replacement within each
    period, keeping each day's figures together, so the components' correlation is preserved and
    the identity holds in every replicate; the intervals are percentiles. Resampling days treats
    them as independent (no weekday stratification or autocorrelation). Dollar effects use LMDI
    weights, which are fixed (the observed totals), so their intervals are the log intervals
    times the same weight. Resamples with a total of zero or less (possible for thin profit
    margins) cannot be logged; more than 1% of them raises InsufficientDataError rather than
    reporting intervals from a truncated distribution.
    """
    _check_boot(n_boot, alpha)
    if (profit_a is None) != (profit_b is None):
        raise ValueError("give daily profit for both periods or for neither")
    inputs = {
        "a": (sessions_a, orders_a, revenue_a) + (() if profit_a is None else (profit_a,)),
        "b": (sessions_b, orders_b, revenue_b) + (() if profit_b is None else (profit_b,)),
    }
    names = ("sessions", "orders", "revenue", "profit")
    periods = []
    for label, arrays in inputs.items():
        rows = tuple(to_float_array(v, f"{n}_{label}") for v, n in zip(arrays, names, strict=False))
        if len({v.size for v in rows}) != 1:
            raise ValueError(f"period {label}: one entry per day for every series")
        flat = np.concatenate(rows)
        if rows[0].size < 2 or np.isnan(flat).any():
            raise InsufficientDataError(f"period {label} needs at least two complete days")
        if (np.concatenate(rows[:3]) < 0).any():
            raise ValueError("daily sessions, orders and revenue must be non-negative")
        if min(float(v.sum()) for v in rows) <= 0:
            raise InsufficientDataError(f"period {label}: every total must be positive to log it")
        periods.append(rows)
    (rows_a, rows_b) = periods
    da, db = rows_a[0].size, rows_b[0].size
    point_a, point_b = _bridge_logs(rows_a, da), _bridge_logs(rows_b, db)
    rng = np.random.default_rng(seed)
    ia = rng.integers(0, da, (n_boot, da))
    ib = rng.integers(0, db, (n_boot, db))
    boot_a = _bridge_logs(tuple(v[ia] for v in rows_a), da)
    boot_b = _bridge_logs(tuple(v[ib] for v in rows_b), db)
    log_days = math.log(db / da)
    steps = len(point_a)
    changes = np.vstack([np.full(n_boot, log_days)] + [boot_b[i] - boot_a[i] for i in range(steps)])
    valid = np.isfinite(changes).all(axis=0)
    if valid.mean() < 1 - MAX_INVALID_SHARE:
        # Dropping more would truncate the bootstrap distribution and bias the intervals.
        raise InsufficientDataError(
            f"{100 * (1 - valid.mean()):.1f}% of resamples have a total that cannot be logged "
            "(no orders or no profit): the bridge's intervals would be biased"
        )
    changes = changes[:, valid]
    point = np.r_[log_days, [point_b[i] - point_a[i] for i in range(steps)]]
    total = float(point.sum())
    total_low, total_high = _percentile_ci(changes.sum(axis=0), alpha)
    lows, highs = _percentile_ci(changes, alpha, axis=1)
    target = "revenue" if steps == 3 else "net_profit"
    total_a, total_b = float(rows_a[-1].sum()), float(rows_b[-1].sum())
    weight = _log_mean(total_b, total_a)
    ids: tuple[BridgeName, ...] = ("calendar_days", "traffic_per_day", "conversion", "aov",
                                   "margin_pct")  # fmt: skip
    values_a = (da, *np.exp(point_a))
    values_b = (db, *np.exp(point_b))
    components = []
    for i in range(steps + 1):
        lo, hi = (None, None) if i == 0 else (float(lows[i]), float(highs[i]))
        components.append(
            BridgeComponent(
                ids[i],
                float(values_a[i]),
                float(values_b[i]),
                float(point[i]),
                lo,
                hi,
                100 * math.expm1(point[i]),
                None if lo is None else 100 * math.expm1(lo),
                None if hi is None else 100 * math.expm1(hi),
                weight * float(point[i]),
                None if lo is None else weight * lo,
                None if hi is None else weight * hi,
                float(point[i] / total) if abs(total) > 1e-12 else None,
            )  # fmt: skip
        )
    return RevenueBridge(
        target, total_a, total_b, total_b - total_a, total, float(total_low), float(total_high),
        100 * math.expm1(total), tuple(components), int(changes.shape[1]), alpha, seed,
    )  # fmt: skip


# --- 8. Sensitivity and influence for regressions -------------------------------------------

EffectScale = Literal["rr", "or", "or_common", "hr", "hr_common", "smd", "difference"]


@dataclass(frozen=True)
class EValue:
    """E-value for unmeasured confounding (VanderWeele & Ding 2017).

    The minimum strength of association, on the risk-ratio scale, that an unmeasured confounder
    would need with both the treatment and the outcome to explain the estimate away (`e_value`)
    or to move the interval to include the null (`e_value_ci`, 1 when it already does).
    `rr*` are the inputs converted to the risk-ratio scale.
    """

    scale: EffectScale
    rr: float
    rr_ci_low: float | None
    rr_ci_high: float | None
    e_value: float
    e_value_ci: float | None


def _e(rr: float) -> float:
    """E = RR + sqrt(RR (RR - 1)) for RR >= 1; protective ratios are inverted first."""
    rr = 1 / rr if rr < 1 else rr
    return rr + math.sqrt(rr * (rr - 1))


def _to_rr(value: float, scale: EffectScale, sd: float | None) -> float:
    """Approximate risk ratio (VanderWeele & Ding 2017, Table 2; VanderWeele 2017 for HR)."""
    if scale in ("rr", "or", "hr"):  # odds and hazard ratios approximate RR for rare outcomes
        if value <= 0:
            raise ValueError("ratios must be positive")
        return value
    if scale == "or_common":
        if value <= 0:
            raise ValueError("ratios must be positive")
        return math.sqrt(value)
    if scale == "hr_common":
        if value <= 0:
            raise ValueError("ratios must be positive")
        root = math.sqrt(value)
        return (1 - 0.5**root) / (1 - 0.5 ** (1 / root)) if value != 1 else 1.0
    if scale not in ("smd", "difference"):
        raise ValueError(f"unknown scale {scale!r}")
    d = value if scale == "smd" else value / sd  # type: ignore[operator]
    return math.exp(0.91 * d)


def e_value(
    estimate: float,
    ci_low: float | None = None,
    ci_high: float | None = None,
    *,
    scale: EffectScale = "rr",
    sd: float | None = None,
) -> EValue:
    """E-value of an estimate and of its interval (VanderWeele & Ding 2017).

    E = RR + sqrt(RR (RR - 1)), with RR < 1 replaced by 1/RR. For the interval, the limit nearer
    the null is used; if the interval includes 1, its E-value is 1. Conversions to RR: odds and
    hazard ratios as-is for rare outcomes; sqrt(OR) and (1 - 0.5^sqrt(HR))/(1 - 0.5^sqrt(1/HR))
    for common ones; for a continuous outcome, a standardized difference d (`smd`, or
    `difference` divided by the outcome's `sd`) maps to RR = exp(0.91 d). A regression
    coefficient on a continuous outcome is a `difference`; pass the outcome's SD.
    """
    if scale == "difference" and not (sd is not None and sd > 0):
        raise ValueError("scale='difference' needs the outcome's standard deviation, sd > 0")
    values = [v for v in (estimate, ci_low, ci_high) if v is not None]
    if not all(math.isfinite(v) for v in values):
        raise ValueError("estimate and interval must be finite")
    if (ci_low is None) != (ci_high is None):
        raise ValueError("give both interval limits or neither")
    rr = _to_rr(estimate, scale, sd)
    low = high = e_ci = None
    if ci_low is not None and ci_high is not None:
        if ci_low > ci_high:
            raise ValueError("ci_low must not exceed ci_high")
        low, high = _to_rr(ci_low, scale, sd), _to_rr(ci_high, scale, sd)
        if low <= 1 <= high:
            e_ci = 1.0
        else:
            e_ci = _e(low if low > 1 else high)
    return EValue(scale, rr, low, high, _e(rr), e_ci)


@dataclass(frozen=True)
class CooksDistance:
    """Cook's distance and leverage for every row of an OLS fit, in input order.

    `flagged` lists rows with D > `threshold` (4 / n), largest first.
    """

    distances: list[float]
    leverage: list[float]
    threshold: float
    flagged: list[int]
    n: int
    p: int


def cooks_distance(x: Any, y: Any, *, add_intercept: bool = True) -> CooksDistance:
    """Cook's distance for OLS (Cook 1977): D_i = e_i^2 h_ii / (p s^2 (1 - h_ii)^2).

    e = residuals, h_ii = leverage (diagonal of the hat matrix, from a thin QR), p = number of
    coefficients, s^2 = e'e / (n - p). The 4/n cut-off is a screening rule, not a test.
    """
    design = np.asarray(x, dtype=float)
    design = design.reshape(-1, 1) if design.ndim == 1 else design
    target = to_float_array(y, "y")
    if design.shape[0] != target.size:
        raise ValueError("x and y must have the same number of rows")
    if not (np.isfinite(design).all() and np.isfinite(target).all()):
        raise ValueError("x and y must be complete and finite")
    if add_intercept:
        design = np.column_stack([np.ones(target.size), design])
    n, p = design.shape
    if n <= p:
        raise InsufficientDataError("Cook's distance needs more rows than coefficients")
    if np.linalg.matrix_rank(design) < p:
        raise ValueError("the design matrix is rank deficient")
    q, _ = np.linalg.qr(design)
    resid = target - q @ (q.T @ target)
    hat = np.sum(q**2, axis=1)
    s2 = float(resid @ resid) / (n - p)
    with np.errstate(divide="ignore", invalid="ignore"):
        dist = resid**2 * hat / (p * s2 * (1 - hat) ** 2) if s2 > 0 else np.zeros(n)
    dist = np.where(np.isfinite(dist), dist, np.inf)
    threshold = 4 / n
    order = np.argsort(-dist, kind="stable")
    flagged = [int(i) for i in order if dist[i] > threshold]
    return CooksDistance(dist.tolist(), hat.tolist(), threshold, flagged, n, p)


# --- 9. Skewed data: medcouple fences, concentration and Lorenz -------------------------------


def medcouple(values: Any) -> float:
    """Medcouple of Brys, Hubert & Struyf (2004): a robust skewness measure in [-1, 1].

    MC = median over x_i <= m <= x_j of h(x_i, x_j) = ((x_j - m) - (m - x_i)) / (x_j - x_i), with
    m the median; pairs of values tied with m get -1, 0 or +1 by their position (the sign
    kernel of the paper). Computed without forming the n^2 kernel: for z = x - m < 0 < z', h <= t
    exactly when z <= z' (t - 1)/(t + 1), so the number of kernel values <= t is a sum of sorted
    searches, and the order statistics are found by bisection on t.
    """
    x = np.sort(finite_values(values, "values", 3))
    z = x - np.median(x)
    neg, pos = z[z < 0], z[z > 0]
    ties = int(np.sum(z == 0))
    total = (neg.size + ties) * (pos.size + ties)
    minus_ones = ties * neg.size + ties * (ties - 1) // 2

    def count_le(t: float) -> int:
        if t >= 1:
            return total
        count = minus_ones + (ties if t >= 0 else 0)
        if neg.size and pos.size and t > -1:  # pairs straddling m have -1 < h < 1
            threshold = pos * ((t - 1) / (t + 1))
            count += int(np.searchsorted(neg, threshold, side="right").sum())
        return count

    def kth(k: int) -> float:
        if count_le(-1.0) >= k:
            return -1.0
        low, high = -1.0, 1.0
        while True:
            mid = (low + high) / 2
            if mid in (low, high):
                return high
            if count_le(mid) >= k:
                high = mid
            else:
                low = mid

    if total % 2:
        return kth(total // 2 + 1)
    return (kth(total // 2) + kth(total // 2 + 1)) / 2


@dataclass(frozen=True)
class AdjustedFences:
    """Skewness-adjusted boxplot fences, with the classic 1.5 IQR fences for comparison."""

    medcouple: float
    q1: float
    q3: float
    iqr: float
    lower: float
    upper: float
    n: int
    n_below: int
    n_above: int
    classic_lower: float
    classic_upper: float
    n_classic_outside: int


def adjusted_boxplot_fences(values: Any, *, k: float = 1.5) -> AdjustedFences:
    """Adjusted boxplot of Hubert & Vandervieren (2008).

    With MC >= 0 the fences are [Q1 - k e^(-4 MC) IQR, Q3 + k e^(3 MC) IQR]; with MC < 0,
    [Q1 - k e^(-3 MC) IQR, Q3 + k e^(4 MC) IQR]. For right-skewed money the upper fence moves
    out, so ordinary large orders are not flagged. Quartiles use numpy's linear definition;
    points strictly outside a fence count as outside.
    """
    if k <= 0:
        raise ValueError("k must be positive")
    x = finite_values(values, "values", 3)
    mc = medcouple(x)
    q1, q3 = (float(v) for v in np.quantile(x, [0.25, 0.75]))
    iqr = q3 - q1
    if mc >= 0:
        lower, upper = q1 - k * math.exp(-4 * mc) * iqr, q3 + k * math.exp(3 * mc) * iqr
    else:
        lower, upper = q1 - k * math.exp(-3 * mc) * iqr, q3 + k * math.exp(4 * mc) * iqr
    c_low, c_high = q1 - k * iqr, q3 + k * iqr
    return AdjustedFences(
        mc, q1, q3, iqr, lower, upper, int(x.size), int(np.sum(x < lower)),
        int(np.sum(x > upper)), c_low, c_high, int(np.sum((x < c_low) | (x > c_high))),
    )  # fmt: skip


@dataclass(frozen=True)
class TopShare:
    top_pct: float
    n_rows: int
    share_pct: float


@dataclass(frozen=True)
class Concentration:
    """How concentrated a non-negative total is (revenue across orders).

    `lorenz_population`/`lorenz_value` are cumulative shares (0 to 1, smallest values first),
    starting at (0, 0) and ending at (1, 1). `gini` is computed from all rows, not the points.
    """

    total: float
    n: int
    top: list[TopShare]
    gini: float
    lorenz_population: list[float]
    lorenz_value: list[float]


def concentration(
    values: Any,
    *,
    top_pct: Sequence[float] = (0.1, 1.0, 10.0),
    max_points: int = 101,
) -> Concentration:
    """Top shares ("top 0.1% of orders = X% of revenue"), the Lorenz curve and the Gini index.

    The top p% is the ceil(p/100 * n) largest rows. Gini G = 2 sum_i i x_(i) / (n sum x)
    - (n + 1)/n with x ascending (equal to the mean absolute difference over 2 * mean). The
    Lorenz curve is interpolated at `max_points` evenly spaced population shares.
    """
    x = np.sort(finite_values(values, "values", 1))
    if (x < 0).any():
        raise ValueError("values must be non-negative")
    total = float(x.sum())
    if total <= 0:
        raise InsufficientDataError("the total is zero: nothing to concentrate")
    if max_points < 2:
        raise ValueError("max_points must be at least 2")
    n = x.size
    descending = x[::-1].cumsum()
    top = []
    for pct in top_pct:
        if not 0 < pct <= 100:
            raise ValueError("top_pct entries must lie in (0, 100]")
        rows = max(1, math.ceil(pct / 100 * n - 1e-9))
        top.append(TopShare(float(pct), rows, 100 * float(descending[rows - 1]) / total))
    ranks = np.arange(1, n + 1)
    gini = float(2 * np.sum(ranks * x) / (n * total) - (n + 1) / n)
    population = np.linspace(0, 1, max_points)
    cumulative = np.r_[0.0, x.cumsum() / total]
    value = np.interp(population, np.arange(n + 1) / n, cumulative)
    return Concentration(total, n, top, gini, population.tolist(), value.tolist())


# --- 10. Moving-block bootstrap for CUSUM-type statistics ------------------------------------


@dataclass(frozen=True)
class BlockBootstrapTest:
    """Moving-block bootstrap p-value for a change statistic.

    p = (1 + #{T* >= T}) / (1 + n_resamples), so it can never be below `p_floor`; `hit_floor`
    says no resample reached the observed statistic, to be printed as "p < 0.001, 999
    resamples" rather than as an exact value. Pin 9's `cusum_p` maps `p_value` to `value` and
    `hit_floor` to `floor_hit`. `few_blocks` (fewer than 8 blocks per series)
    warns that the p-value is optimistic: for an AR(1) with rho 0.9 and n = 90 (about 4 blocks)
    the 5% test rejected 13-16% of series without a change, against 5-6% at n = 365, rho 0.7.
    """

    statistic: float
    p_value: float
    n_resamples: int
    n_exceed: int
    p_floor: float
    hit_floor: bool
    block_length: int
    few_blocks: bool
    seed: int
    method: str


MIN_BLOCKS = 8  # fewer blocks per series than this and the bootstrap null is too coarse


def cusum_statistic(values: Any) -> float:
    """max_k |S_k| / (s sqrt(n)), S_k = sum_{i<=k} (x_i - mean x), s the sample SD.

    Under independence it converges to the supremum of a Brownian bridge (Kolmogorov law).
    """
    x = finite_values(values, "values", 3)
    return float(_cusum_rows(x[None, :])[0])


def _cusum_rows(rows: np.ndarray) -> np.ndarray:
    centred = rows - rows.mean(axis=1, keepdims=True)
    path = np.abs(np.cumsum(centred, axis=1)).max(axis=1)
    sd = rows.std(axis=1, ddof=1)
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.where(sd > 0, path / (sd * math.sqrt(rows.shape[1])), 0.0)


def block_length_ar1(values: Any) -> int:
    """Block length from the AR(1) plug-in of the Politis & White (2004) rule for the moving
    block bootstrap (corrected by Patton, Politis & White 2009).

    b = (2 G^2 / D)^(1/3) n^(1/3) with G = sum |k| R(k) and D = 4/3 (sum R(k))^2; for an AR(1)
    with lag-1 autocorrelation rho this is (6 rho^2 / (1 - rho^2)^2)^(1/3) n^(1/3). rho is
    estimated from the demeaned series and clipped to [0, 0.95]; b is at least 1 and at most n/3.
    """
    x = finite_values(values, "values", 8)
    centred = x - x.mean()
    denominator = float(centred @ centred)
    rho = float(centred[1:] @ centred[:-1]) / denominator if denominator > 0 else 0.0
    rho = min(max(rho, 0.0), 0.95)
    b = (6 * rho**2 / (1 - rho**2) ** 2) ** (1 / 3) * x.size ** (1 / 3)
    return int(min(max(1, math.ceil(b)), x.size // 3))


def block_bootstrap_test(
    values: Any,
    *,
    statistic: Callable[[np.ndarray], float] | None = None,
    block_length: int | None = None,
    n_resamples: int = 999,
    seed: int = SEED,
) -> BlockBootstrapTest:
    """Moving-block bootstrap (Kunsch 1989) p-value for a CUSUM-type change statistic.

    The null series is x - mean(x) (no change in level); blocks of `block_length` consecutive
    values, starting anywhere, are concatenated and cut to length n, which keeps the short-range
    autocorrelation that an iid permutation destroys. The default block length is
    `block_length_ar1` (1 for a series without positive lag-1 autocorrelation). The default
    statistic is `cusum_statistic`; any callable on a 1-D array can be passed. A real shift
    inflates the null series' variance and its autocorrelation, so the test is conservative
    under the alternative.
    """
    x = finite_values(values, "values", 8)
    n = x.size
    length = block_length_ar1(x) if block_length is None else int(block_length)
    if not 1 <= length < n:
        raise ValueError("block_length must be at least 1 and shorter than the series")
    if n_resamples < 99:
        raise ValueError("n_resamples must be at least 99")
    stat_rows = _cusum_rows if statistic is None else (
        lambda rows: np.array([statistic(row) for row in rows])
    )  # fmt: skip
    observed = float(stat_rows(x[None, :])[0])
    null = x - x.mean()
    rng = np.random.default_rng(seed)
    blocks = math.ceil(n / length)
    exceed = 0
    chunk = max(1, _CHUNK_CELLS // (blocks * length))
    for start in range(0, n_resamples, chunk):
        size = min(chunk, n_resamples - start)
        starts = rng.integers(0, n - length + 1, (size, blocks))
        index = (starts[:, :, None] + np.arange(length)).reshape(size, -1)[:, :n]
        exceed += int(np.sum(stat_rows(null[index]) >= observed - 1e-12 * abs(observed)))
    floor = 1 / (n_resamples + 1)
    return BlockBootstrapTest(
        observed, (1 + exceed) / (n_resamples + 1), n_resamples, exceed, floor, exceed == 0,
        length, n / length < MIN_BLOCKS, seed, f"moving-block bootstrap, block length {length}",
    )  # fmt: skip


# --- 11. Rate vs mix, sign test, Cochran-Mantel-Haenszel -------------------------------------


@dataclass(frozen=True)
class RateMixBreakdown:
    """Kitagawa rate vs mix split of an overall rate change (b - a) with bootstrap intervals.

    All `*_pp` are percentage points; `rate_effect_pp + mix_effect_pp == change_pp`, also in
    every replicate. Per-segment effects are point estimates in segment order.
    """

    segments: list[str]
    rate_a_pct: float
    rate_b_pct: float
    change_pp: float
    change_ci_low_pp: float
    change_ci_high_pp: float
    rate_effect_pp: float
    rate_ci_low_pp: float
    rate_ci_high_pp: float
    mix_effect_pp: float
    mix_ci_low_pp: float
    mix_ci_high_pp: float
    segment_rate_effects_pp: list[float]
    segment_mix_effects_pp: list[float]
    n_boot: int
    alpha: float
    seed: int


def _check_counts(*pairs: np.ndarray) -> None:
    """Complete, non-negative whole-number counts, with successes <= trials in each pair."""
    for v in pairs:
        if np.isnan(v).any() or (v < 0).any() or (v != np.round(v)).any():
            raise ValueError("counts must be complete non-negative whole numbers")
    for k, n in zip(pairs[::2], pairs[1::2], strict=True):
        if (k > n).any():
            raise ValueError("successes cannot exceed trials")


def _kitagawa(k_a, n_a, k_b, n_b):
    """Symmetric Kitagawa (1955) effects per segment along the last axis (fractions).

    rate = (r_b - r_a)(s_a + s_b)/2, mix = (s_b - s_a)(r_a + r_b)/2, with shares s and rates r.
    A segment empty in one period borrows the other period's rate (all of it is mix); empty in
    both, it contributes nothing.
    """
    with np.errstate(divide="ignore", invalid="ignore"):
        r_a, r_b = k_a / n_a, k_b / n_b
    r_a = np.where(n_a > 0, r_a, np.where(n_b > 0, r_b, 0.0))
    r_b = np.where(n_b > 0, r_b, r_a)
    s_a = n_a / n_a.sum(axis=-1, keepdims=True)
    s_b = n_b / n_b.sum(axis=-1, keepdims=True)
    return (r_b - r_a) * (s_a + s_b) / 2, (s_b - s_a) * (r_a + r_b) / 2


def rate_mix_breakdown(
    successes_a: Any,
    trials_a: Any,
    successes_b: Any,
    trials_b: Any,
    *,
    segments: Sequence[str] | None = None,
    n_boot: int = 2000,
    alpha: float = 0.05,
    seed: int = SEED,
) -> RateMixBreakdown:
    """Rate vs mix breakdown ("channels got better" vs "traffic moved") with percentile CIs.

    Point estimates as `services.modeling.kitagawa_decomposition`. The bootstrap resamples units
    (sessions) independently within each period: segment trials ~ Multinomial(N, n/N), then
    successes ~ Binomial(trials, k/n). Clustering by customer is not reflected.
    """
    _check_boot(n_boot, alpha)
    named = {"successes_a": successes_a, "trials_a": trials_a,
             "successes_b": successes_b, "trials_b": trials_b}  # fmt: skip
    arrays = [to_float_array(v, name) for name, v in named.items()]
    k_a, n_a, k_b, n_b = arrays
    size = k_a.size
    if size == 0 or any(v.size != size for v in arrays):
        raise ValueError("every count array needs one entry per segment")
    _check_counts(k_a, n_a, k_b, n_b)
    if n_a.sum() <= 0 or n_b.sum() <= 0:
        raise InsufficientDataError("a period has no observations")
    labels = (
        [str(s) for s in segments] if segments is not None else [str(i + 1) for i in range(size)]
    )
    if len(labels) != size:
        raise ValueError("segments must name every segment")
    rate, mix = _kitagawa(k_a, n_a, k_b, n_b)
    rng = np.random.default_rng(seed)

    def replicate(k, n):
        trials = rng.multinomial(int(n.sum()), n / n.sum(), size=n_boot).astype(float)
        with np.errstate(divide="ignore", invalid="ignore"):
            p = np.where(n > 0, k / n, 0.0)
        return rng.binomial(trials.astype(np.int64), p).astype(float), trials

    bk_a, bn_a = replicate(k_a, n_a)
    bk_b, bn_b = replicate(k_b, n_b)
    b_rate, b_mix = _kitagawa(bk_a, bn_a, bk_b, bn_b)
    rate_draws, mix_draws = 100 * b_rate.sum(axis=1), 100 * b_mix.sum(axis=1)
    ch_low, ch_high = _percentile_ci(rate_draws + mix_draws, alpha)
    r_low, r_high = _percentile_ci(rate_draws, alpha)
    m_low, m_high = _percentile_ci(mix_draws, alpha)
    total_a, total_b = k_a.sum() / n_a.sum(), k_b.sum() / n_b.sum()
    return RateMixBreakdown(
        labels, 100 * float(total_a), 100 * float(total_b), 100 * float(rate.sum() + mix.sum()),
        float(ch_low), float(ch_high), 100 * float(rate.sum()), float(r_low), float(r_high),
        100 * float(mix.sum()), float(m_low), float(m_high), (100 * rate).tolist(),
        (100 * mix).tolist(), n_boot, alpha, seed,
    )  # fmt: skip


@dataclass(frozen=True)
class SignTest:
    """Exact two-sided sign test of "as many segments went up as down" (zeros dropped)."""

    n_up: int
    n_down: int
    n_zero: int
    p_value: float


def sign_test(changes: Any) -> SignTest:
    """Two-sided exact binomial test of n_up out of n_up + n_down against 1/2.

    Six of six channels up gives p = 2 * 0.5^6 = 0.031. Exact zeros are dropped (Dixon & Mood
    1946).
    """
    x = finite_values(changes, "changes", 1)
    up, down = int(np.sum(x > 0)), int(np.sum(x < 0))
    if up + down == 0:
        raise InsufficientDataError("every change is zero")
    p_value = float(stats.binomtest(up, up + down, 0.5).pvalue)
    return SignTest(up, down, int(x.size - up - down), p_value)


@dataclass(frozen=True)
class CmhResult:
    """Cochran-Mantel-Haenszel test across strata and the Mantel-Haenszel common odds ratio.

    `odds_ratio` is odds(b) / odds(a), pooled across strata, with the Robins-Breslow-Greenland
    interval.
    """

    statistic: float
    p_value: float
    correction: bool
    odds_ratio: float
    or_ci_low: float
    or_ci_high: float
    n_strata: int
    alpha: float


def cochran_mantel_haenszel(
    successes_a: Any,
    trials_a: Any,
    successes_b: Any,
    trials_b: Any,
    *,
    correction: bool = False,
    alpha: float = 0.05,
) -> CmhResult:
    """CMH test that the rate is the same in both periods within every stratum (channel).

    Per stratum the 2x2 table is [[k_b, n_b - k_b], [k_a, n_a - k_a]] with total n. With
    E = n_b (k_a + k_b) / n and V = n_a n_b (k_a + k_b)(n - k_a - k_b) / (n^2 (n - 1)), the
    statistic (|sum (k_b - E)| - 0.5 [correction])^2 / sum V is chi-square with 1 df
    (Mantel & Haenszel 1959). Common odds ratio OR = sum(a d / n) / sum(b c / n), with the
    Robins, Breslow & Greenland (1986) variance of log OR. Strata with fewer than 2 rows are
    dropped.
    """
    _check_alpha(alpha)
    counts = (successes_a, trials_a, successes_b, trials_b)
    k_a, n_a, k_b, n_b = (to_float_array(v, "counts") for v in counts)
    if not k_a.size == n_a.size == k_b.size == n_b.size:
        raise ValueError("every count array needs one entry per stratum")
    _check_counts(k_a, n_a, k_b, n_b)
    a, b, c, d = k_b, n_b - k_b, k_a, n_a - k_a
    n = a + b + c + d
    keep = n >= 2
    a, b, c, d, n = a[keep], b[keep], c[keep], d[keep], n[keep]
    if a.size == 0:
        raise InsufficientDataError("no stratum has two or more rows")
    expected = (a + b) * (a + c) / n
    variance = (a + b) * (c + d) * (a + c) * (b + d) / (n**2 * (n - 1))
    if variance.sum() <= 0:
        raise InsufficientDataError("no stratum has variation in both rows and columns")
    gap = abs(float(np.sum(a - expected))) - (0.5 if correction else 0.0)
    statistic = max(gap, 0.0) ** 2 / float(variance.sum())
    p_value = float(stats.chi2.sf(statistic, 1))
    r, s = a * d / n, b * c / n
    big_r, big_s = float(r.sum()), float(s.sum())
    if big_r <= 0 or big_s <= 0:
        odds, low, high = (math.inf if big_s <= 0 else 0.0), math.nan, math.nan
    else:
        p, q = (a + d) / n, (b + c) / n
        var_log = (
            float(np.sum(p * r)) / (2 * big_r**2)
            + float(np.sum(p * s + q * r)) / (2 * big_r * big_s)
            + float(np.sum(q * s)) / (2 * big_s**2)
        )
        odds = big_r / big_s
        half = _z(alpha) * math.sqrt(var_log)
        low, high = odds * math.exp(-half), odds * math.exp(half)
    return CmhResult(statistic, p_value, correction, odds, low, high, int(a.size), alpha)


# --- 12. Two-level hierarchical shrinkage ---------------------------------------------------


@dataclass(frozen=True)
class ShrunkUnit:
    """One unit (campaign). Rates in percent; rank 1 is the highest adjusted rate.

    `ci_*` is the credible interval of the adjusted rate; `rank_low`/`rank_high` the interval of
    its rank across posterior draws.
    """

    label: str
    group: str
    successes: int
    trials: int
    raw_pct: float
    adjusted_pct: float
    ci_low_pct: float
    ci_high_pct: float
    rank: int
    rank_low: int
    rank_high: int


@dataclass(frozen=True)
class ShrunkGroup:
    """One group (channel): its adjusted typical rate and credible interval, in percent."""

    label: str
    n_units: int
    adjusted_pct: float
    ci_low_pct: float
    ci_high_pct: float


@dataclass(frozen=True)
class HierarchicalShrinkage:
    """Campaign rates shrunk toward their channel, channels toward the overall rate.

    `tau` (between campaigns within a channel) and `omega` (between channels) are standard
    deviations on the logit scale, with profile-likelihood intervals; a lower limit of 0 means
    the data are compatible with no variation at that level. None when they were supplied.
    `overall_pct` is expit(mu), the rate of a typical campaign in a typical channel (not the
    pooled sum k / sum n). `tau_pp` (and its interval) is tau in percentage points at that rate,
    by the delta method: 100 * tau * p (1 - p). Pin 10 maps `ci_*_pct` to `cred_*_pct`.
    """

    units: list[ShrunkUnit]
    groups: list[ShrunkGroup]
    overall_pct: float
    tau: float
    tau_ci_low: float | None
    tau_ci_high: float | None
    tau_pp: float
    tau_ci_low_pp: float | None
    tau_ci_high_pp: float | None
    omega: float
    omega_ci_low: float | None
    omega_ci_high: float | None
    method: str
    n_draws: int
    alpha: float
    seed: int


_SD_BOUNDS = (1e-4, 5.0)


def _reml(y: np.ndarray, s2: np.ndarray, member: np.ndarray, tau: float, omega: float) -> float:
    """REML log-likelihood (up to a constant) of y ~ N(mu 1, S + tau^2 I + omega^2 Z Z').

    O(m) by Woodbury, since every unit is in one group: with d = s^2 + tau^2 and
    a_g = sum_{i in g} 1/d_i, V^-1 x = x/d - c_g (sum_{i in g} x_i/d_i) / d with
    c_g = omega^2 / (1 + omega^2 a_g), and log|V| = sum log d + sum_g log(1 + omega^2 a_g).
    """
    d = s2 + tau**2
    a = np.bincount(member, weights=1 / d)
    c = omega**2 / (1 + omega**2 * a)

    def solve(x: np.ndarray) -> np.ndarray:
        return x / d - c[member] * np.bincount(member, weights=x / d, minlength=a.size)[member] / d

    ones = np.ones(y.size)
    info = float(ones @ solve(ones))
    mu = float(ones @ solve(y)) / info
    resid = y - mu
    log_det = float(np.sum(np.log(d)) + np.sum(np.log1p(omega**2 * a)))
    return -0.5 * (log_det + math.log(info) + float(resid @ solve(resid)))


def _fit_variances(y, s2, member, fix_tau, fix_omega, *, penalize_tau=False):
    """Maximize the REML likelihood over log tau and log omega (either may be fixed).

    With `penalize_tau` the objective is REML + log(tau), the boundary-avoiding penalized
    likelihood of Chung, Rabe-Hesketh, Dorie, Gelman and Liu (2013, Psychometrika 78:685): the
    mode of the posterior under a Gamma(2, rate -> 0) prior on tau. It is a no-op once tau is
    well identified and keeps the estimate off zero when REML would return the boundary. The
    returned third value is always the plain REML log-likelihood at the returned estimate.
    """
    lo, hi = (math.log(b) for b in _SD_BOUNDS)
    free = [fix_tau is None, fix_omega is None]
    penalty = penalize_tau and free[0]

    def unpack(theta):
        it = iter(theta)
        tau = math.exp(next(it)) if free[0] else fix_tau
        omega = math.exp(next(it)) if free[1] else fix_omega
        return tau, omega

    if not any(free):
        return fix_tau, fix_omega, _reml(y, s2, member, fix_tau, fix_omega)
    best = None
    starts = [math.log(v) for v in (0.05, 0.3, 1.0)]
    for start in starts:
        x0 = [start] * sum(free)
        fit = optimize.minimize(
            lambda t: -_reml(y, s2, member, *unpack(t)) - (t[0] if penalty else 0.0), x0,
            method="L-BFGS-B", bounds=[(lo, hi)] * sum(free),
        )  # fmt: skip
        if best is None or fit.fun < best.fun:
            best = fit
    tau, omega = unpack(best.x)
    return tau, omega, _reml(y, s2, member, tau, omega)


def _profile_interval(which, estimate, peak, y, s2, member, alpha, other_fixed):
    """Profile-likelihood interval for tau (which=0) or omega (which=1): REML drop of chi2_1/2."""
    cut = peak - float(stats.chi2.isf(alpha, 1)) / 2

    def profile(value: float) -> float:
        fixed = (value, other_fixed) if which == 0 else (other_fixed, value)
        return _fit_variances(y, s2, member, *fixed)[2] - cut

    low_end, high_end = _SD_BOUNDS
    lower = 0.0
    if profile(low_end) < 0:
        lower = optimize.brentq(profile, low_end, estimate, xtol=1e-6)
    upper = high_end
    if profile(high_end) < 0:
        upper = optimize.brentq(profile, estimate, high_end, xtol=1e-6)
    return lower, upper


def hierarchical_shrinkage(
    successes: Any,
    trials: Any,
    groups: Sequence[str],
    *,
    labels: Sequence[str] | None = None,
    tau: float | None = None,
    omega: float | None = None,
    n_draws: int = 4000,
    alpha: float = 0.05,
    seed: int = SEED,
) -> HierarchicalShrinkage:
    """Two-level shrinkage of rates: campaigns within channels (normal approximation).

    On the empirical-logit scale y_i = logit((k + 1/2) / (n + 1)) with sampling variance
    s_i^2 = 1/(k + 1/2) + 1/(n - k + 1/2) (Cox & Snell 1989), the model is
    y_i = mu + u_channel + v_i + e_i, u ~ N(0, omega^2), v ~ N(0, tau^2), e_i ~ N(0, s_i^2),
    with a flat prior on mu. omega is a REML estimate (or the supplied value). tau is the mode of
    the penalized REML, REML + log(tau) (Chung et al. 2013, a Gamma(2, rate -> 0) prior): plain
    REML puts tau on its lower bound whenever the campaigns vary no more than their sampling
    noise, which pools every campaign fully into its channel, whereas the penalty returns a
    small positive tau so each campaign keeps a little of its own signal. It changes nothing
    material when tau is well identified. omega is left unpenalized (channels are few but
    REML puts it in the interior; penalizing it would move the channel rates). Both
    parameters keep profile-likelihood intervals of the plain REML, so a `tau` interval can
    start at 0 although the point estimate does not. Given them, the posterior of every
    campaign's logit is Gaussian (a Bayesian linear model with prior precisions 0, 1/omega^2 and
    1/tau^2), which gives the credible intervals; ranks come from `n_draws` joint posterior
    draws. Empirical Bayes: uncertainty in tau and omega is not propagated, so intervals are
    slightly narrow when there are few channels. Adjusted rates are expit of the posterior mean
    (posterior medians).
    """
    _check_alpha(alpha)
    k, n = to_float_array(successes, "successes"), to_float_array(trials, "trials")
    m = k.size
    if n.size != m or len(groups) != m:
        raise ValueError("successes, trials and groups need one entry per unit")
    _check_counts(k, n)
    if (n < 1).any():
        raise ValueError("every unit needs at least one trial")
    if m < 3:
        raise InsufficientDataError("shrinkage needs at least three units")
    if n_draws < 100:
        raise ValueError("n_draws must be at least 100")
    for value, name in ((tau, "tau"), (omega, "omega")):
        if value is not None and not _SD_BOUNDS[0] <= value <= _SD_BOUNDS[1]:
            raise ValueError(f"{name} must lie between {_SD_BOUNDS[0]} and {_SD_BOUNDS[1]}")
    unit_labels = [str(v) for v in labels] if labels is not None else [str(i + 1) for i in range(m)]
    if len(unit_labels) != m:
        raise ValueError("labels must name every unit")
    group_labels, member = np.unique(np.asarray([str(g) for g in groups]), return_inverse=True)
    y = special.logit((k + 0.5) / (n + 1))
    s2 = 1 / (k + 0.5) + 1 / (n - k + 0.5)
    tau_hat, omega_hat, peak = _fit_variances(y, s2, member, tau, omega, penalize_tau=True)
    # Intervals are profiles of the plain REML, so they are cut from (and bracketed at) its own
    # maximum; at a large alpha the penalized tau can lie outside that cut, so the interval is
    # then widened to keep the point estimate inside it.
    plain_tau, plain_omega, peak = tau_hat, omega_hat, peak
    if tau is None:
        plain_tau, plain_omega, peak = _fit_variances(y, s2, member, tau, omega)
    tau_ci = omega_ci = (None, None)
    if tau is None:
        low, high = _profile_interval(0, plain_tau, peak, y, s2, member, alpha, omega)
        tau_ci = (min(low, tau_hat), max(high, tau_hat))
    if omega is None:
        low, high = _profile_interval(1, plain_omega, peak, y, s2, member, alpha, tau)
        omega_ci = (min(low, omega_hat), max(high, omega_hat))

    # Posterior of beta = (mu, u_1..u_G, v_1..v_m) given tau and omega.
    g = group_labels.size
    membership = (member[:, None] == np.arange(g)).astype(float)
    design = np.column_stack([np.ones(m), membership, np.eye(m)])
    prior = np.r_[0.0, np.full(g, 1 / omega_hat**2), np.full(m, 1 / tau_hat**2)]
    precision = design.T @ (design / s2[:, None]) + np.diag(prior)
    cov_beta = np.linalg.inv(precision)
    mean_beta = cov_beta @ (design.T @ (y / s2))
    unit_map = design  # theta_i = mu + u_g + v_i
    group_map = np.column_stack([np.ones(g), np.eye(g), np.zeros((g, m))])
    theta, cov = unit_map @ mean_beta, unit_map @ cov_beta @ unit_map.T
    phi, cov_g = group_map @ mean_beta, group_map @ cov_beta @ group_map.T
    z = _z(alpha)
    sd, sd_g = np.sqrt(np.diag(cov)), np.sqrt(np.diag(cov_g))

    rng = np.random.default_rng(seed)
    chol = np.linalg.cholesky(cov + 1e-12 * np.eye(m))
    draws = theta + rng.standard_normal((n_draws, m)) @ chol.T
    ranks = (-draws).argsort(axis=1).argsort(axis=1) + 1
    rank_low = np.quantile(ranks, alpha / 2, axis=0, method="lower")
    rank_high = np.quantile(ranks, 1 - alpha / 2, axis=0, method="higher")
    point_rank = (-theta).argsort().argsort() + 1
    units = [
        ShrunkUnit(
            unit_labels[i],
            str(group_labels[member[i]]),
            int(k[i]),
            int(n[i]),
            100 * float(k[i] / n[i]),
            100 * float(special.expit(theta[i])),
            100 * float(special.expit(theta[i] - z * sd[i])),
            100 * float(special.expit(theta[i] + z * sd[i])),
            int(point_rank[i]),
            int(rank_low[i]),
            int(rank_high[i]),
        )  # fmt: skip
        for i in range(m)
    ]
    shrunk_groups = [
        ShrunkGroup(
            str(group_labels[j]),
            int(np.sum(member == j)),
            100 * float(special.expit(phi[j])),
            100 * float(special.expit(phi[j] - z * sd_g[j])),
            100 * float(special.expit(phi[j] + z * sd_g[j])),
        )  # fmt: skip
        for j in range(g)
    ]
    overall = float(special.expit(mean_beta[0]))
    to_pp = 100 * overall * (1 - overall)
    tau_ci_pp = tuple(None if v is None else to_pp * v for v in tau_ci)
    return HierarchicalShrinkage(
        units, shrunk_groups, 100 * overall, tau_hat, *tau_ci, to_pp * tau_hat, *tau_ci_pp,
        omega_hat, *omega_ci, "two-level normal approximation on the empirical logit (REML)",
        n_draws, alpha, seed,
    )  # fmt: skip
