"""Two-group comparison, Wilson intervals and Benjamini-Hochberg false discovery control.

Differences are always second group minus first (`b - a`).
"""

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any, Literal

import numpy as np
import pandas as pd
from scipy import optimize, stats
from statsmodels.stats.power import NormalIndPower

from app.schemas import Assumption, Interpretation
from app.services import SEED, InsufficientDataError, finite_values, to_float_array
from app.services.interpret import (
    Unit,
    assumption,
    build_interpretation,
    format_change,
    format_number,
    format_p,
)

Kind = Literal["auto", "welch", "mannwhitney", "two_proportion"]
TestName = Literal["welch_t", "mann_whitney_u", "two_proportion_z"]

SKEW_LIMIT = 2.0  # |skewness| above this makes the mean a poor summary: use ranks
SMALL_N = 30
MIN_EXPECTED = 10
N_BOOT = 5000
TARGET_POWER = 0.8
SHAPIRO_MAX_N = 5000  # scipy's p-value is unreliable above this
# Tied samples this small get a permutation p-value: the normal approximation is optimistic.
EXACT_MIN_N, EXACT_TOTAL_N, EXACT_RESAMPLES = 8, 200, 20000

TEST_LABELS = {
    "welch_t": "Welch's t-test (unequal variances), two-sided",
    "mann_whitney_u": "Mann-Whitney U rank test, two-sided",
    "two_proportion_z": "Two-proportion z-test (pooled), two-sided",
}


@dataclass(frozen=True)
class GroupSummary:
    """One group. `ci_low`/`ci_high` are in percent for rates, else in metric units.

    The interval is Wilson (rates), t-based for the mean (Welch) or the distribution-free
    order-statistic interval for the median (Mann-Whitney). The median interval is None when the
    group is too small to reach the requested coverage (n < 6 at 95%).
    """

    name: str
    n: int
    ci_low: float | None
    ci_high: float | None
    successes: int | None = None
    rate_pct: float | None = None
    mean: float | None = None
    median: float | None = None
    sd: float | None = None


@dataclass(frozen=True)
class Histogram:
    bin_edges: list[float]
    counts: list[int]


@dataclass(frozen=True)
class ComparisonResult:
    """Outcome of `compare_two_groups`.

    `diff` and its interval (percentile bootstrap; Newcombe if that would have zero width) are in
    `diff_units`: percentage points for rates, metric units otherwise (difference in means for
    Welch, in medians for Mann-Whitney). `mde` is the smallest effect detectable with 80% power,
    in `mde_units`.
    """

    test: TestName
    reason: str
    groups: tuple[GroupSummary, GroupSummary]
    estimand: Literal["rate_difference", "mean_difference", "median_difference"]
    diff: float
    diff_units: Literal["pp", "metric"]
    ci_low: float
    ci_high: float
    relative_lift_pct: float | None
    statistic: float | None
    df: float | None
    p_value: float | None
    alpha: float
    significant: bool
    effect_size_name: Literal["cohens_h", "cohens_d", "rank_biserial"]
    effect_size: float | None
    power: float | None
    mde: float | None
    mde_units: Literal["pp", "metric", "rank_biserial"]
    n_dropped: int
    bootstrap: Histogram
    interpretation: Interpretation

    def as_api_result(self) -> dict[str, Any]:
        """The `result` object of POST /api/statlab/hypothesis (fixture shape in API.md)."""
        binary = self.test == "two_proportion_z"
        fields = (
            ("name", "n", "successes", "rate_pct", "ci_low", "ci_high")
            if binary
            else ("name", "n", "mean", "median", "sd", "ci_low", "ci_high")
        )
        statistic_name = {"two_proportion_z": "z", "welch_t": "t", "mann_whitney_u": "u"}[self.test]
        result: dict[str, Any] = {
            "test": self.test,
            "reason": self.reason,
            "groups": [{f: getattr(group, f) for f in fields} for group in self.groups],
            "diff_pp" if binary else "diff": self.diff,
            "relative_lift_pct": self.relative_lift_pct,
            "ci_low": self.ci_low,
            "ci_high": self.ci_high,
            statistic_name: self.statistic,
            "p_value": self.p_value,
            "alpha": self.alpha,
            "significant": self.significant,
            self.effect_size_name: self.effect_size,
            "power": self.power,
            "mde_pp" if binary else "mde": self.mde,
        }
        if not binary:
            result |= {"estimand": self.estimand, "df": self.df, "mde_units": self.mde_units}
        return result

    def as_api_charts(self) -> dict[str, Any]:
        """The `charts` object of POST /api/statlab/hypothesis."""
        binary = self.test == "two_proportion_z"
        return {
            "group_rates" if binary else "group_summaries": self.as_api_result()["groups"],
            "bootstrap_diff_pp" if binary else "bootstrap_diff": {
                "bin_edges": self.bootstrap.bin_edges,
                "counts": self.bootstrap.counts,
            },
        }


@dataclass(frozen=True)
class WilsonInterval:
    successes: int
    trials: int
    rate_pct: float
    ci_low_pct: float
    ci_high_pct: float
    alpha: float
    interpretation: Interpretation


@dataclass(frozen=True)
class FdrResult:
    """Benjamini-Hochberg output in input order. A missing p-value keeps a `None` q-value."""

    p_values: list[float | None]
    q_values: list[float | None]
    rejected: list[bool]
    n_tests: int
    n_rejected: int
    fdr_q: float
    interpretation: Interpretation


def wilson_bounds(
    successes: np.ndarray, trials: np.ndarray, alpha: float = 0.05
) -> tuple[np.ndarray, np.ndarray]:
    """Wilson score interval, as fractions, for arrays of counts (Wilson, 1927).

    (p + z^2/2n +/- z * sqrt(p(1-p)/n + z^2/4n^2)) / (1 + z^2/n), with p = k/n.
    """
    k = np.asarray(successes, dtype=float)
    n = np.asarray(trials, dtype=float)
    z = stats.norm.isf(alpha / 2)
    p = k / n
    denominator = 1 + z**2 / n
    centre = (p + z**2 / (2 * n)) / denominator
    half = z * np.sqrt(p * (1 - p) / n + z**2 / (4 * n**2)) / denominator
    low = np.where(k == 0, 0.0, np.clip(centre - half, 0, 1))
    high = np.where(k == n, 1.0, np.clip(centre + half, 0, 1))
    return low, high


def _check_alpha(alpha: float, name: str = "alpha") -> None:
    if not 0 < alpha < 1:
        raise ValueError(f"{name} must be strictly between 0 and 1")


def wilson_ci(successes: int, trials: int, alpha: float = 0.05) -> WilsonInterval:
    """Wilson score confidence interval for a proportion (formula in `wilson_bounds`)."""
    _check_alpha(alpha)
    finite = math.isfinite(trials) and math.isfinite(successes)
    if not finite or trials != int(trials) or successes != int(successes):
        raise ValueError("successes and trials must be whole numbers")
    if trials < 1:
        raise InsufficientDataError("a proportion needs at least one trial")
    if not 0 <= successes <= trials:
        raise ValueError("successes must lie between 0 and trials")
    low, high = wilson_bounds(np.array(successes), np.array(trials), alpha)
    rate_pct = 100 * successes / trials
    low_pct, high_pct = 100 * float(low), 100 * float(high)
    level = f"{100 * (1 - alpha):g}%"
    interpretation = build_interpretation(
        headline=f"The rate is {rate_pct:.1f}%, plausibly {low_pct:.1f}% to {high_pct:.1f}%",
        takeaway=(
            f"{int(successes)} of {int(trials)} observations succeeded. The {level} interval shows "
            "the underlying rates that are compatible with this sample."
        ),
        action=(
            "Collect more data before comparing or ranking this rate."
            if trials < SMALL_N
            else "Quote the interval alongside the rate when comparing it with others."
        ),
        test="Wilson score interval",
        statistics={"rate_pct": rate_pct, "ci_low_pct": low_pct, "ci_high_pct": high_pct,
                    "n": trials, "alpha": alpha},
        assumptions=[
            assumption("Independent trials", True, "Assumed; not testable from the counts."),
            assumption(f"At least {SMALL_N} trials", trials >= SMALL_N, f"n = {int(trials)}."),
        ],
    )  # fmt: skip
    return WilsonInterval(
        int(successes), int(trials), rate_pct, low_pct, high_pct, alpha, interpretation
    )


def bh_fdr(p_values: Sequence[float], q: float = 0.05) -> FdrResult:
    """Benjamini-Hochberg (1995) step-up procedure controlling the false discovery rate at `q`.

    Adjusted values are q_(i) = min over j >= i of (m / j) * p_(j), capped at 1; a hypothesis is
    rejected when its q-value is at most `q`.
    """
    _check_alpha(q, "q")
    if pd.Series(p_values).isin([np.inf, -np.inf]).any():
        raise ValueError("p-values must lie between 0 and 1")
    p = to_float_array(p_values, "p_values")
    present = ~np.isnan(p)
    if not present.any():
        raise InsufficientDataError("no p-values to adjust")
    if ((p[present] < 0) | (p[present] > 1)).any():
        raise ValueError("p-values must lie between 0 and 1")
    adjusted = np.full(p.shape, np.nan)
    adjusted[present] = stats.false_discovery_control(p[present], method="bh")
    rejected = np.where(present, adjusted <= q, False)
    n_tests, n_rejected = int(present.sum()), int(rejected.sum())
    n_raw = int((p[present] <= q).sum())
    interpretation = build_interpretation(
        headline=f"{n_rejected} of {n_tests} comparisons survive multiple-testing correction",
        takeaway=(
            f"{n_raw} of {n_tests} look significant one at a time at {q:g}; "
            f"{n_rejected} remain after Benjamini-Hochberg adjustment."
        ),
        action=(
            "Act only on the comparisons that survive correction."
            if n_rejected
            else "Treat the individual winners as chance until more data arrives."
        ),
        test="Benjamini-Hochberg false discovery rate",
        statistics={
            "n_tests": n_tests,
            "n_rejected": n_rejected,
            "n_nominally_significant": n_raw,
            "fdr_q": q,
            "min_q_value": float(np.nanmin(adjusted)),
        },
        assumptions=[
            assumption(
                "Independent or positively dependent tests",
                True,
                "Assumed; Benjamini-Hochberg needs it to hold the false discovery rate.",
            )
        ],
    )
    as_list = lambda a: [None if math.isnan(v) else float(v) for v in a]  # noqa: E731
    return FdrResult(
        as_list(p),
        as_list(adjusted),
        [bool(v) for v in rejected],
        n_tests,
        n_rejected,
        q,
        interpretation,
    )


# --- Two-group comparison -------------------------------------------------------------------


def _is_binary(*groups: np.ndarray) -> bool:
    return all(np.isin(group, (0.0, 1.0)).all() for group in groups)


def _is_constant(group: np.ndarray) -> bool:
    return bool(np.ptp(group) == 0)


def _skew(group: np.ndarray) -> float:
    return 0.0 if _is_constant(group) else float(stats.skew(group))


def _shapiro_p(group: np.ndarray, seed: int) -> float | None:
    if group.size < 3 or _is_constant(group):
        return None
    if group.size > SHAPIRO_MAX_N:
        group = np.random.default_rng(seed).choice(group, SHAPIRO_MAX_N, replace=False)
    return float(stats.shapiro(group).pvalue)


def _select_test(a: np.ndarray, b: np.ndarray, kind: Kind, seed: int) -> tuple[TestName, str]:
    """Choose the test, and say why.

    auto: 0/1 data -> two-proportion z; else no within-group variation, |skew| > SKEW_LIMIT, or
    a group below SMALL_N that fails Shapiro-Wilk -> Mann-Whitney U; else Welch's t.
    """
    forced: dict[str, TestName] = {
        "welch": "welch_t",
        "mannwhitney": "mann_whitney_u",
        "two_proportion": "two_proportion_z",
    }
    if kind != "auto":
        if kind not in forced:
            raise ValueError(f"unknown kind {kind!r}")
        if kind == "two_proportion" and not _is_binary(a, b):
            raise ValueError("the two-proportion test needs 0/1 data")
        return forced[kind], f"Requested by the caller (kind='{kind}')."
    if _is_binary(a, b):
        return "two_proportion_z", "Binary outcome compared across two independent groups."
    if _is_constant(a) and _is_constant(b):
        return "mann_whitney_u", "Neither group varies, so a t-test is undefined; ranks are used."
    worst_skew = max(abs(_skew(a)), abs(_skew(b)))
    if worst_skew > SKEW_LIMIT:
        return (
            "mann_whitney_u",
            f"Continuous outcome with heavy skew (|skewness| {worst_skew:.1f} > {SKEW_LIMIT:g}), "
            "so a rank test replaces the comparison of means.",
        )
    smallest = min(a.size, b.size)
    if smallest < SMALL_N:
        failed = [p for p in (_shapiro_p(a, seed), _shapiro_p(b, seed)) if p is not None]
        if failed and min(failed) < 0.05:
            return (
                "mann_whitney_u",
                f"Small sample (n = {smallest} < {SMALL_N}) that fails the Shapiro-Wilk normality "
                f"check (p = {min(failed):.3g}), so a rank test is used.",
            )
        return (
            "welch_t",
            f"Continuous outcome; the small sample (n = {smallest}) shows no clear departure from "
            "normality. Welch's t-test does not assume equal variances.",
        )
    return (
        "welch_t",
        f"Continuous outcome, both groups have n >= {SMALL_N} and |skewness| <= {SKEW_LIMIT:g}. "
        "Welch's t-test does not assume equal variances.",
    )


def _bootstrap_difference(
    a: np.ndarray,
    b: np.ndarray,
    statistic: Callable[..., np.ndarray],
    n_boot: int,
    rng: np.random.Generator,
) -> np.ndarray:
    """Resample each group with replacement; return `statistic(b*) - statistic(a*)` per draw."""
    draws = np.empty(n_boot)
    chunk = max(1, 2_000_000 // (a.size + b.size))
    for start in range(0, n_boot, chunk):
        size = min(chunk, n_boot - start)
        sample_a = a[rng.integers(0, a.size, (size, a.size))]
        sample_b = b[rng.integers(0, b.size, (size, b.size))]
        draws[start : start + size] = statistic(sample_b, axis=1) - statistic(sample_a, axis=1)
    return draws


def _relative_lift(base: float, other: float) -> float | None:
    return None if base == 0 else 100 * (other - base) / abs(base)


def _noncentral_power(shift: float, alpha: float) -> float:
    """Two-sided power of a normal test whose statistic has mean `shift`."""
    z = stats.norm.isf(alpha / 2)
    return float(stats.norm.sf(z - abs(shift)) + stats.norm.cdf(-z - abs(shift)))


def _detectable_shift(alpha: float) -> float:
    """z_(1-alpha/2) + z_power: the standardized mean shift detectable with TARGET_POWER.

    Meaningless when alpha >= TARGET_POWER, where a test with no effect already reaches the
    target; callers report no MDE then.
    """
    return float(stats.norm.isf(alpha / 2) + stats.norm.ppf(TARGET_POWER))


def _proportion_power(
    p_a: float, p_b: float, n_a: int, n_b: int, alpha: float
) -> tuple[float, float, float | None]:
    """Cohen's h, observed power and MDE in points (from group a's rate), via the arcsine scale."""
    phi_a, phi_b = 2 * math.asin(math.sqrt(p_a)), 2 * math.asin(math.sqrt(p_b))
    h = phi_b - phi_a
    power = float(NormalIndPower().power(abs(h), n_a, alpha, ratio=n_b / n_a))
    h_mde = _detectable_shift(alpha) / math.sqrt(n_a * n_b / (n_a + n_b))
    direction = 1 if h >= 0 else -1
    mde = None
    for sign in (direction, -direction) if alpha < TARGET_POWER else ():
        target = phi_a + sign * h_mde
        if 0 <= target <= math.pi:
            mde = 100 * abs(math.sin(target / 2) ** 2 - p_a)
            break
    return h, power, mde


def _welch_error(a: np.ndarray, b: np.ndarray) -> tuple[float, float]:
    """Standard error of mean(b) - mean(a) and the Welch-Satterthwaite degrees of freedom."""
    u, v = a.var(ddof=1) / a.size, b.var(ddof=1) / b.size
    df = (u + v) ** 2 / (u**2 / (a.size - 1) + v**2 / (b.size - 1))
    return math.sqrt(u + v), float(df)


def _t_power(noncentrality: float, df: float, alpha: float) -> float:
    """Two-sided power of a t-test with the given noncentrality and degrees of freedom."""
    shift = abs(noncentrality)
    critical = stats.t.isf(alpha / 2, df)
    upper = float(stats.nct.sf(critical, df, shift))
    lower = float(stats.nct.cdf(-critical, df, shift))
    if math.isfinite(upper):
        return min(upper + (lower if math.isfinite(lower) else 0.0), 1.0)
    # scipy's noncentral t returns NaN for large noncentrality, where the normal limit is exact.
    return _noncentral_power(shift, alpha)


def _t_mde(df: float, alpha: float) -> float | None:
    """The noncentrality (difference / standard error) detectable with TARGET_POWER."""
    normal = _detectable_shift(alpha)
    gap = lambda shift: _t_power(shift, df, alpha) - TARGET_POWER  # noqa: E731
    low, high = 0.5 * normal, 1.5 * normal  # the t answer is never far below the normal one
    for _ in range(20):
        if gap(high) > 0:
            break
        high *= 1.5
    if not gap(low) < 0 < gap(high):
        return None
    return float(optimize.brentq(gap, low, high))


def _rank_test(a: np.ndarray, b: np.ndarray, seed: int) -> tuple[float, float]:
    """U for group b and its two-sided p-value; small tied samples use permutations."""
    combined = np.concatenate([a, b])
    tied = np.unique(combined).size < combined.size
    method: str | stats.PermutationMethod = "auto"
    if tied and min(a.size, b.size) <= EXACT_MIN_N and combined.size <= EXACT_TOTAL_N:
        method = stats.PermutationMethod(
            n_resamples=EXACT_RESAMPLES, rng=np.random.default_rng(seed)
        )
    ranked = stats.mannwhitneyu(b, a, alternative="two-sided", method=method)
    return float(ranked.statistic), float(ranked.pvalue)


def _rank_power(
    a: np.ndarray, b: np.ndarray, effect: float, alpha: float
) -> tuple[float | None, float | None]:
    """Observed power and rank-biserial MDE by Noether's (1987) approximation, with ties.

    theta = P(b > a) + P(tie)/2 has null variance (N + 1 - sum(t^3 - t) / (N(N - 1))) /
    (12 n_a n_b), where t are the sizes of the tied groups.
    """
    combined = np.concatenate([a, b])
    total = combined.size
    counts = np.unique(combined, return_counts=True)[1].astype(float)
    spread = total + 1 - float(np.sum(counts**3 - counts)) / (total * (total - 1))
    if spread <= 1e-9:  # every value identical
        return None, None
    scale = math.sqrt(12 * a.size * b.size / spread)
    needed = 2 * _detectable_shift(alpha) / scale
    reachable = alpha < TARGET_POWER and needed <= 1
    return _noncentral_power((effect / 2) * scale, alpha), needed if reachable else None


def _median_interval(group: np.ndarray, alpha: float) -> tuple[float | None, float | None]:
    """Distribution-free interval for the median from binomial order statistics.

    Even (min, max) covers only 1 - 2 * 0.5^n, so smaller samples get no interval.
    """
    ordered = np.sort(group)
    if 2 * 0.5**ordered.size > alpha:
        return None, None
    rank = max(int(stats.binom.ppf(alpha / 2, ordered.size, 0.5)), 1)
    return float(ordered[rank - 1]), float(ordered[ordered.size - rank])


def _newcombe_interval(
    groups: tuple[GroupSummary, GroupSummary], diff: float
) -> tuple[float, float]:
    """Newcombe's (1998) interval for a difference of proportions from two Wilson intervals.

    Used when the bootstrap interval has zero width (for example no successes or no failures),
    which would claim certainty.
    """
    a, b = groups
    low = diff - math.hypot(b.rate_pct - b.ci_low, a.ci_high - a.rate_pct)
    high = diff + math.hypot(b.ci_high - b.rate_pct, a.rate_pct - a.ci_low)
    return low, high


def _mean_interval(group: np.ndarray, alpha: float) -> tuple[float, float]:
    mean = float(group.mean())
    half = float(stats.t.isf(alpha / 2, group.size - 1) * group.std(ddof=1) / math.sqrt(group.size))
    return mean - half, mean + half


def _continuous_group(
    name: str, group: np.ndarray, interval: tuple[float | None, float | None]
) -> GroupSummary:
    return GroupSummary(
        name=name,
        n=int(group.size),
        ci_low=interval[0],
        ci_high=interval[1],
        mean=float(group.mean()),
        median=float(np.median(group)),
        sd=float(group.std(ddof=1)),
    )


def _rate_group(name: str, group: np.ndarray, alpha: float) -> GroupSummary:
    successes = int(group.sum())
    low, high = wilson_bounds(np.array(successes), np.array(group.size), alpha)
    return GroupSummary(
        name=name,
        n=int(group.size),
        ci_low=100 * float(low),
        ci_high=100 * float(high),
        successes=successes,
        rate_pct=100 * successes / group.size,
    )


def _assumptions(
    test: TestName, reason: str, a: np.ndarray, b: np.ndarray, seed: int
) -> list[Assumption]:
    smallest = min(a.size, b.size)
    checks = [
        assumption("Test selection", True, reason),
        assumption("Independent observations", True, "Assumed; not testable from the values."),
        assumption(
            f"At least {SMALL_N} observations per group",
            smallest >= SMALL_N,
            f"Smallest group has n = {smallest}.",
        ),
    ]
    if test == "two_proportion_z":
        pooled = (a.sum() + b.sum()) / (a.size + b.size)
        expected = smallest * min(pooled, 1 - pooled)
        checks.append(
            assumption(
                f"Expected counts of at least {MIN_EXPECTED}",
                expected >= MIN_EXPECTED,
                f"Smallest expected cell is {expected:.1f}."
                + (
                    ""
                    if expected >= MIN_EXPECTED
                    else " The p-value is from Fisher's exact test; power and the minimum "
                    "detectable effect are not reported."
                ),
            )
        )
        return checks
    normality = [p for p in (_shapiro_p(a, seed), _shapiro_p(b, seed)) if p is not None]
    normal = len(normality) == 2 and min(normality) >= 0.05
    checks.append(
        assumption(
            "Approximately normal groups",
            normal,
            f"Skewness {_skew(a):.2f} and {_skew(b):.2f}; "
            + (
                f"smallest Shapiro-Wilk p = {min(normality):.3g}."
                if normality
                else "Shapiro-Wilk is undefined here."
            ),
        )
    )
    if _is_constant(a) and _is_constant(b):
        checks.append(assumption("Within-group variation", False, "Neither group varies."))
        return checks
    levene_p = float(stats.levene(a, b, center="median").pvalue)
    equal = math.isfinite(levene_p) and levene_p >= 0.05
    note = f"Brown-Forsythe (median Levene) {format_p(levene_p)}. " + (
        "Welch's test does not require equal variances."
        if test == "welch_t"
        else "With unequal spreads, read the result as a tendency, not a pure median shift."
    )
    checks.append(assumption("Similar spread", equal, note))
    return checks


def _group_words(name: str) -> str:
    """A group called `none` reads as a missing word unless it is quoted as a group."""
    return f'the "{name}" group' if name.lower() == "none" else name


def _interpret_comparison(
    *,
    test: TestName,
    names: tuple[str, str],
    groups: tuple[GroupSummary, GroupSummary],
    diff: float,
    direction: float,
    ci: tuple[float, float],
    p_value: float | None,
    alpha: float,
    significant: bool,
    mde: float | None,
    mde_units: str,
    label: str,
    interval_kind: str,
    statistics: dict[str, float | None],
    assumptions: list[Assumption],
    unit: Unit | None,
) -> Interpretation:
    a_name, b_name = (_group_words(name) for name in names)
    small = min(group.n for group in groups) < SMALL_N
    interval = ""
    if ci[0] != ci[1]:
        interval = (
            f"; {100 * (1 - alpha):g}% {interval_kind} interval for the difference "
            f"{format_number(ci[0], unit)} to {format_number(ci[1], unit)}"
        )
    word = "above" if diff >= 0 else "below"
    if test == "two_proportion_z":
        comparison = (
            f"{b_name} is at {groups[1].rate_pct:.2f}%, {abs(diff):.2f} points {word} "
            f"{a_name} at {groups[0].rate_pct:.2f}%"
        )
    elif test == "welch_t":
        comparison = (
            f"{b_name} averages {format_number(groups[1].mean, unit)}, "
            f"{format_change(abs(diff), unit)} {word} "
            f"{a_name} at {format_number(groups[0].mean, unit)}"
        )
    else:
        comparison = (
            f"A value from {b_name} exceeds one from {a_name} {50 * (direction + 1):.0f}% of the "
            f"time (ties count half). The median is {format_number(groups[1].median, unit)} "
            f"in {b_name} and {format_number(groups[0].median, unit)} in {a_name}"
        )
    takeaway = f"{comparison} ({format_p(p_value)}{interval})."

    detectable = ""
    if mde is not None:
        sized = {
            "pp": f"{format_number(mde)} points",
            "metric": format_change(mde, unit),
            "rank_biserial": f"{format_number(mde)} in rank-biserial terms",
        }
        detectable = f" This sample could reliably detect a difference of about {sized[mde_units]}."
    if p_value is None:
        headline = f"{a_name} and {b_name} cannot be tested: neither group varies"
        action = "Check the metric and filters; a significance test needs variation."
    elif significant:
        higher = "higher" if direction > 0 else "lower"
        verb = "tends to be" if test == "mann_whitney_u" else "is"
        headline = f"{b_name} {verb} {higher} than {a_name} beyond sampling noise"
        action = (
            "Treat the difference as real, judge whether its size matters, and rule out "
            "confounders before attributing a cause."
        )
    else:
        headline = f"No reliable difference between {a_name} and {b_name}"
        takeaway += " A gap this size is compatible with sampling noise."
        action = "Do not act on this difference yet." + detectable
    if small:
        action += f" At least one group has fewer than {SMALL_N} observations: treat with caution."
    return build_interpretation(
        headline=headline[:1].upper() + headline[1:] if headline.startswith("the ") else headline,
        takeaway=takeaway[:1].upper() + takeaway[1:] if takeaway.startswith("the ") else takeaway,
        action=action,
        test=label,
        statistics=statistics,
        assumptions=assumptions,
        notes=(
            (
                "The interval for the difference is a seeded percentile bootstrap and"
                if interval_kind == "bootstrap"
                else "Resampling gave an interval of zero width, so the interval for the "
                "difference is Newcombe's, built from Wilson intervals. It"
            )
            + " can disagree slightly with the p-value near the threshold. Observed power "
            "restates the p-value; use the minimum detectable effect (80% power) for planning."
            + (
                " Mann-Whitney tests whether one group tends to be larger; power and the minimum "
                "detectable effect use Noether's approximation."
                if test == "mann_whitney_u"
                else ""
            )
        ),
    )


def compare_two_groups(
    a: Sequence[float],
    b: Sequence[float],
    kind: Kind = "auto",
    *,
    names: tuple[str, str] = ("A", "B"),
    alpha: float = 0.05,
    n_boot: int = N_BOOT,
    seed: int = SEED,
    unit: Unit | None = None,
) -> ComparisonResult:
    """Compare two independent samples; missing values are dropped.

    `kind="auto"` follows the rule in `_select_test`; the reason is returned and logged as the
    first assumption. Two-proportion z uses the pooled standard error,
    z = (p_b - p_a) / sqrt(p(1-p)(1/n_a + 1/n_b)); when an expected cell is below MIN_EXPECTED the
    p-value comes from Fisher's exact test and power/MDE are None. Welch power and MDE use the
    Welch standard error and degrees of freedom. Raises InsufficientDataError when a group has
    fewer than two values. `p_value` is None only when Welch's t is forced on two constant,
    different groups.
    """
    _check_alpha(alpha)
    if n_boot < 1:
        raise ValueError("n_boot must be positive")
    values_a = finite_values(a, names[0], minimum=2)
    values_b = finite_values(b, names[1], minimum=2)
    n_dropped = len(a) + len(b) - values_a.size - values_b.size
    test, reason = _select_test(values_a, values_b, kind, seed)
    n_a, n_b = int(values_a.size), int(values_b.size)
    rng = np.random.default_rng(seed)
    checks = _assumptions(test, reason, values_a, values_b, seed)
    if n_dropped:
        checks.append(assumption("Complete data", False, f"Dropped {n_dropped} missing values."))
    extra: dict[str, float | None] = {}
    df: float | None = None
    label = TEST_LABELS[test]

    if test == "two_proportion_z":
        p_a, p_b = float(values_a.mean()), float(values_b.mean())
        pooled = float((values_a.sum() + values_b.sum()) / (n_a + n_b))
        se = math.sqrt(pooled * (1 - pooled) * (1 / n_a + 1 / n_b))
        statistic: float | None = 0.0 if se == 0 else (p_b - p_a) / se
        p_value: float | None = 1.0 if se == 0 else float(2 * stats.norm.sf(abs(statistic)))
        sparse = min(n_a, n_b) * min(pooled, 1 - pooled) < MIN_EXPECTED
        groups = (_rate_group(names[0], values_a, alpha), _rate_group(names[1], values_b, alpha))
        estimand, diff_units = "rate_difference", "pp"
        diff = 100 * (p_b - p_a)
        direction = diff
        draws = 100 * (rng.binomial(n_b, p_b, n_boot) / n_b - rng.binomial(n_a, p_a, n_boot) / n_a)
        lift = _relative_lift(p_a, p_b)
        effect_name = "cohens_h"
        effect, power, mde = _proportion_power(p_a, p_b, n_a, n_b, alpha)
        mde_units = "pp"
        if sparse:  # the normal approximation fails: exact p-value, no approximate power
            table = [[values_b.sum(), n_b - values_b.sum()], [values_a.sum(), n_a - values_a.sum()]]
            extra["z_p_value"] = p_value
            p_value = float(stats.fisher_exact(np.array(table, dtype=int)).pvalue)
            extra["fisher_p_value"] = p_value
            label = "Fisher's exact test, two-sided (pooled z shown for reference)"
            reason += " Expected counts are small, so the p-value is from Fisher's exact test."
            checks[0] = assumption("Test selection", True, reason)
            power = mde = None
    else:
        mean_a, mean_b = float(values_a.mean()), float(values_b.mean())
        pooled_sd = math.sqrt(
            ((n_a - 1) * values_a.var(ddof=1) + (n_b - 1) * values_b.var(ddof=1)) / (n_a + n_b - 2)
        )
        both_constant = _is_constant(values_a) and _is_constant(values_b)
        cohens_d = None if both_constant else (mean_b - mean_a) / pooled_sd
        diff_units = "metric"
        if test == "welch_t":
            estimand = "mean_difference"
            center, interval = np.mean, _mean_interval
            base, other = mean_a, mean_b
            effect_name, effect = "cohens_d", cohens_d
            mde_units = "metric"
            direction = mean_b - mean_a
            if both_constant:
                same = values_a[0] == values_b[0]
                statistic, p_value = (0.0, 1.0) if same else (None, None)
                power = mde = None
            else:
                welch = stats.ttest_ind(values_b, values_a, equal_var=False)
                statistic, p_value = float(welch.statistic), float(welch.pvalue)
                se, df = _welch_error(values_a, values_b)
                power = _t_power((mean_b - mean_a) / se, df, alpha)
                detectable = _t_mde(df, alpha)
                mde = None if detectable is None else detectable * se
        else:
            if both_constant and values_a[0] == values_b[0]:
                statistic, p_value = n_a * n_b / 2, 1.0
            else:
                statistic, p_value = _rank_test(values_a, values_b, seed)
            estimand = "median_difference"
            center, interval = np.median, _median_interval
            base, other = float(np.median(values_a)), float(np.median(values_b))
            effect_name, effect = "rank_biserial", 2 * statistic / (n_a * n_b) - 1
            power, mde = _rank_power(values_a, values_b, effect, alpha)
            mde_units = "rank_biserial"
            direction = effect
            extra["cohens_d"] = cohens_d
        groups = (
            _continuous_group(names[0], values_a, interval(values_a, alpha)),
            _continuous_group(names[1], values_b, interval(values_b, alpha)),
        )
        diff = other - base
        if any(group.ci_low is None for group in groups):
            checks.append(
                assumption(
                    "Enough values for a median interval",
                    False,
                    "A group is too small for a distribution-free interval at this level.",
                )
            )
        draws = _bootstrap_difference(values_a, values_b, center, n_boot, rng)
        lift = _relative_lift(base, other)

    ci = tuple(float(v) for v in np.quantile(draws, [alpha / 2, 1 - alpha / 2]))
    interval_kind = "bootstrap"
    if test == "two_proportion_z" and ci[0] == ci[1]:
        ci, interval_kind = _newcombe_interval(groups, diff), "Newcombe"
    counts, edges = np.histogram(draws, bins=30)
    significant = p_value is not None and p_value < alpha
    statistic_name = {"two_proportion_z": "z", "welch_t": "t", "mann_whitney_u": "u"}[test]
    statistics: dict[str, float | None] = {
        statistic_name: statistic,
        "df": df,
        "p_value": p_value,
        "diff_pp" if diff_units == "pp" else "diff": diff,
        "ci_low": ci[0],
        "ci_high": ci[1],
        "relative_lift_pct": lift,
        effect_name: effect,
        "power": power,
        "mde_pp" if mde_units == "pp" else "mde": mde,
        **extra,
    }
    interpretation = _interpret_comparison(
        unit=unit,
        test=test,
        names=names,
        groups=groups,
        diff=diff,
        direction=direction,
        ci=ci,
        p_value=p_value,
        alpha=alpha,
        significant=significant,
        mde=mde,
        mde_units=mde_units,
        label=label,
        interval_kind=interval_kind,
        statistics=statistics,
        assumptions=checks,
    )
    return ComparisonResult(
        test=test,
        reason=reason,
        groups=groups,
        estimand=estimand,
        diff=float(diff),
        diff_units=diff_units,
        ci_low=ci[0],
        ci_high=ci[1],
        relative_lift_pct=lift,
        statistic=statistic,
        df=df,
        p_value=p_value,
        alpha=alpha,
        significant=bool(significant),
        effect_size_name=effect_name,
        effect_size=None if effect is None else float(effect),
        power=power,
        mde=mde,
        mde_units=mde_units,
        n_dropped=int(n_dropped),
        bootstrap=Histogram([float(v) for v in edges], [int(v) for v in counts]),
        interpretation=interpretation,
    )
