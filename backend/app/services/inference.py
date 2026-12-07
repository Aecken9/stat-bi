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
from dataclasses import dataclass
from typing import Any, Literal

import numpy as np
import pandas as pd
from scipy import optimize, stats

from app.services import InsufficientDataError, finite_values, to_float_array
from app.services.hypothesis import wilson_bounds

Verdict = Literal["clear_change", "inconclusive", "no_meaningful_change"]


def _check_alpha(alpha: float, name: str = "alpha") -> None:
    if not 0 < alpha < 1:
        raise ValueError(f"{name} must be strictly between 0 and 1")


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
    """A change classified for the UI (stats-audit D1).

    `within_threshold` says the interval lies inside +/- threshold, so a clear change can also be
    too small to matter (`clear_change` with `within_threshold=True`). `p_agrees` and
    `tost_agrees` check that the supplied p-values tell the same story as the interval; None when
    the p-value was not supplied.
    """

    verdict: Verdict
    estimate: float
    ci_low: float
    ci_high: float
    threshold: float
    excludes_zero: bool
    within_threshold: bool
    p_value: float | None
    tost_p: float | None
    alpha: float
    p_agrees: bool | None
    tost_agrees: bool | None
    reason: str


def verdict(
    estimate: float,
    ci_low: float,
    ci_high: float,
    threshold: float,
    p_value: float | None = None,
    tost_p: float | None = None,
    *,
    alpha: float = 0.05,
) -> VerdictResult:
    """Three-state verdict on a change, from its interval (stats-audit D1).

    Rule, in this order: **clear change** if the interval excludes 0; **no meaningful change** if
    it lies inside (-threshold, +threshold); otherwise **inconclusive** (the data are compatible
    with no change and with a change worth acting on). `threshold` is the smallest change worth
    acting on, in the estimate's units, and must be positive.

    The interval decides; the p-values are cross-checks. A 1 - alpha interval inside +/- threshold
    is TOST at level alpha/2 per side (Schuirmann 1987), so it is slightly stricter than
    `tost_p < alpha`; a 1 - 2*alpha interval matches TOST at alpha exactly.
    """
    _check_alpha(alpha)
    values = (estimate, ci_low, ci_high, threshold)
    if not all(math.isfinite(v) for v in values):
        raise ValueError("estimate, interval and threshold must be finite")
    if ci_low > ci_high:
        raise ValueError("ci_low must not exceed ci_high")
    if threshold <= 0:
        raise ValueError("threshold must be positive")
    excludes_zero = ci_low > 0 or ci_high < 0
    within = -threshold < ci_low and ci_high < threshold
    if excludes_zero:
        state: Verdict = "clear_change"
        reason = "The interval excludes zero"
        if within:
            reason += f", but the whole interval is smaller than the threshold of {threshold:g}"
    elif within:
        state = "no_meaningful_change"
        reason = f"The interval lies inside +/-{threshold:g}, the smallest change worth acting on"
    else:
        state = "inconclusive"
        reason = (
            f"The interval includes zero and changes of at least {threshold:g}: "
            "the data cannot tell them apart"
        )
    p_agrees = None if p_value is None else (p_value < alpha) == excludes_zero
    tost_agrees = None if tost_p is None else (tost_p < alpha) == within
    return VerdictResult(
        state, float(estimate), float(ci_low), float(ci_high), float(threshold), excludes_zero,
        within, p_value, tost_p, alpha, p_agrees, tost_agrees, reason,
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
    _check_alpha(alpha)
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


def score_z(successes_a: int, trials_a: int, successes_b: int, trials_b: int, delta: float = 0.0):
    """Farrington-Manning score statistic for H0: p_b - p_a = delta (fractions).

    z = (p^_b - p^_a - delta) / sqrt(p~_b(1 - p~_b)/n_b + p~_a(1 - p~_a)/n_a), with p~ the MLEs
    under H0. At delta = 0 this is the pooled two-proportion z-test (uncorrected Pearson).
    """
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
) -> TostResult:
    """TOST for a difference in proportions p_b - p_a within +/- `threshold_pp` points.

    Each one-sided test is the Farrington-Manning score test at the margin (`score_z`), with
    p_L = P(Z > z(-delta)) and p_U = P(Z < z(+delta)). The reported interval is Newcombe's
    1 - 2*alpha hybrid score interval. `estimate`, `se` and the interval are in points; `se` is
    the unrestricted Wald standard error, for reference.
    """
    _check_alpha(alpha)
    if not threshold_pp > 0:
        raise ValueError("threshold_pp must be positive")
    ka, na = _counts(successes_a, trials_a, "a")
    kb, nb = _counts(successes_b, trials_b, "b")
    delta = threshold_pp / 100
    p_lower = float(stats.norm.sf(score_z(ka, na, kb, nb, -delta)))
    p_upper = float(stats.norm.cdf(score_z(ka, na, kb, nb, delta)))
    p_a, p_b = ka / na, kb / nb
    low, high = _newcombe(ka, na, kb, nb, 2 * alpha)
    se = 100 * math.sqrt(p_a * (1 - p_a) / na + p_b * (1 - p_b) / nb)
    p_value = max(p_lower, p_upper)
    return TostResult(
        100 * (p_b - p_a), threshold_pp, se, p_lower, p_upper, p_value, None, 100 * low,
        100 * high, alpha, p_value < alpha, "Farrington-Manning score TOST",
    )  # fmt: skip


# --- 2. Proportions: Newcombe interval with the score test ----------------------------------


@dataclass(frozen=True)
class ProportionDifference:
    """p_b - p_a with Newcombe's hybrid score interval and the pooled score test.

    `p_value` is the pooled score (Pearson) test. `p_value_interval` inverts the Newcombe interval
    (the largest alpha at which it still covers 0), so `p_value_interval < alpha` exactly when the
    interval excludes 0. `consistent` says whether `p_value` agrees with the interval; the two can
    differ only when p is within a hair of alpha.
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
    p_value_interval: float
    alpha: float
    consistent: bool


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


def _newcombe_p(ka: int, na: int, kb: int, nb: int) -> float:
    """The alpha at which the Newcombe interval's nearer bound touches 0 (test inversion)."""
    d = kb / nb - ka / na
    if d == 0:
        return 1.0
    side = 0 if d > 0 else 1  # the lower bound crosses 0 for an increase, the upper for a decrease

    def bound(z: float) -> float:
        return _newcombe(ka, na, kb, nb, 2 * float(stats.norm.sf(z)))[side]

    top = 8.0  # p ~ 1e-15; beyond this the Wilson bounds lose precision
    if (bound(top) > 0) == (d > 0):
        return float(2 * stats.norm.sf(top))
    z_star = optimize.brentq(bound, 1e-9, top, xtol=1e-12)
    return float(2 * stats.norm.sf(z_star))


def proportion_difference(
    successes_a: int, trials_a: int, successes_b: int, trials_b: int, *, alpha: float = 0.05
) -> ProportionDifference:
    """Difference of two independent proportions, b - a, in percentage points.

    Interval: Newcombe (1998) hybrid score, method 10 (see `_newcombe`); it stays inside
    [-100, 100] and keeps near-nominal coverage for small or extreme counts. Test: the pooled
    score z, z = (p_b - p_a) / sqrt(p(1 - p)(1/n_a + 1/n_b)) with p = (k_a + k_b)/(n_a + n_b).
    """
    _check_alpha(alpha)
    ka, na = _counts(successes_a, trials_a, "a")
    kb, nb = _counts(successes_b, trials_b, "b")
    p_a, p_b = ka / na, kb / nb
    low, high = _newcombe(ka, na, kb, nb, alpha)
    z = score_z(ka, na, kb, nb)
    p_value = float(2 * stats.norm.sf(abs(z))) if math.isfinite(z) else 0.0
    p_interval = _newcombe_p(ka, na, kb, nb)
    excludes = low > 0 or high < 0
    return ProportionDifference(
        ka, na, kb, nb, 100 * p_a, 100 * p_b, 100 * (p_b - p_a), 100 * low, 100 * high,
        100 * (p_b / p_a - 1) if p_a > 0 else None, float(z), p_value, p_interval, alpha,
        (p_value < alpha) == excludes,
    )  # fmt: skip


# --- 3. Cluster-robust ratio (delta method) --------------------------------------------------


@dataclass(frozen=True)
class RatioEstimate:
    """A ratio sum(y) / sum(n) with a cluster-robust standard error.

    `se_iid` treats every row as its own cluster; `design_effect` = (se / se_iid)^2.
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
    alpha: float


@dataclass(frozen=True)
class RatioDifference:
    """R_b - R_a with a cluster-robust standard error that allows clusters to span both groups.

    `relative_pct` = 100 (R_b / R_a - 1) with its interval from the log ratio (delta method).
    """

    a: RatioEstimate
    b: RatioEstimate
    diff: float
    se: float
    ci_low: float
    ci_high: float
    z: float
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
    with a missing y or n are dropped (`n_dropped`). Interval: R +/- z * se (normal).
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
    half = _z(alpha) * se
    return RatioEstimate(
        ratio, se, ratio - half, ratio + half, float(num.sum()), total_n, int(num.size), g,
        int((~keep).sum()), se_iid, variance / iid_variance if iid_variance > 0 else None, alpha,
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
    by value; missing ids are singleton clusters. Test: z = diff / se, two-sided normal p.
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
    half = _z(alpha) * se
    z = diff / se if se > 0 else (0.0 if diff == 0 else math.copysign(math.inf, diff))
    p_value = float(2 * stats.norm.sf(abs(z)))
    rel = rel_low = rel_high = None
    if a.ratio > 0 and b.ratio > 0:
        log_scores = np.concatenate(
            [-resid_a / (a.ratio * a.denominator), resid_b / (b.ratio * b.denominator)]
        )
        log_se = math.sqrt(_clustered_variance(log_scores, codes)[0])
        log_ratio = math.log(b.ratio / a.ratio)
        rel = 100 * math.expm1(log_ratio)
        rel_low = 100 * math.expm1(log_ratio - _z(alpha) * log_se)
        rel_high = 100 * math.expm1(log_ratio + _z(alpha) * log_se)
    return RatioDifference(
        a, b, diff, se, diff - half, diff + half, float(z), p_value, rel, rel_low, rel_high, g,
        alpha,
    )  # fmt: skip
