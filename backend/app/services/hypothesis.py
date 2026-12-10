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

from app.schemas import (
    Assumption,
    ContinuousMethod,
    DollarImpact,
    EvidenceLevel,
    Interpretation,
    PowerAtTarget,
    StudyDesign,
    Verdict,
    VerdictBasis,
    VerdictUnit,
)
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


# --- Wave 5 Hypothesis Engine (API.md Wave 5 pins 1 and 6) ----------------------------------

DEFAULT_THRESHOLDS: dict[str, float] = {
    "converted": 0.5,  # percentage points
    "gross_revenue": 5.0,  # USD
}

MIN_CLUSTERS_FOR_BOOT = 20
MAX_INVALID_BOOT_SHARE = 0.01
_CLUSTER_CHUNK_CELLS = 2_000_000


@dataclass(frozen=True)
class DollarImpactContext:
    """Monthly volume and value-per-unit scaling for `dollar_impact` (API.md Wave 5 pin 6)."""

    volume_per_month: float
    value_per_unit: float = 1.0
    is_rate_pp: bool = False


@dataclass(frozen=True)
class HypothesisAnalysis:
    """Complete Wave 5 two-group hypothesis comparison for `POST /api/statlab/hypothesis`."""

    result: dict[str, Any]
    charts: dict[str, Any]
    interpretation: Interpretation
    design: StudyDesign
    verdict: Verdict
    power_at_target: PowerAtTarget | None
    mde_text: str | None
    dollar_impact: DollarImpact | None
    clustered_by: str | None
    continuous_method: ContinuousMethod | None


def _minus(text: str) -> str:
    """Replace ASCII hyphen-minus before digits or '$' with typographic minus (−, U+2212)."""
    return text.replace("-$", "−$").replace("-", "−") if text.startswith("-") else text


def _fmt_signed_pp(value: float, decimals: int = 2) -> str:
    if value < 0:
        return f"−{abs(value):.{decimals}f} pp"
    return f"+{value:.{decimals}f} pp"


def _fmt_signed_pct(value: float, decimals: int = 1) -> str:
    if value < 0:
        return f"−{abs(value):.{decimals}f}%"
    return f"+{value:.{decimals}f}%"


def _fmt_signed_metric(value: float, unit: Unit | None) -> str:
    if value < 0:
        return f"−{format_number(abs(value), unit)}"
    return f"+{format_number(value, unit)}"


def _fmt_threshold(threshold: float, unit: VerdictUnit) -> str:
    if unit == "pp":
        return f"{format_number(threshold)} pp"
    if unit == "usd":
        return format_number(threshold, "usd")
    if unit == "ms":
        return format_number(threshold, "ms")
    if unit == "pct":
        return f"{format_number(threshold)}%"
    return format_number(threshold)


def _factorize_pair_clusters(
    cluster_a: Sequence[Any], cluster_b: Sequence[Any]
) -> tuple[np.ndarray, np.ndarray, int]:
    """Integer cluster codes shared across groups; missing ids become singleton clusters."""
    joined = pd.concat(
        [pd.Series(cluster_a, dtype=object), pd.Series(cluster_b, dtype=object)],
        ignore_index=True,
    )
    codes, _ = pd.factorize(joined, use_na_sentinel=True)
    missing = codes < 0
    start = int(codes.max()) + 1 if codes.size and not missing.all() else 0
    codes = codes.copy()
    codes[missing] = start + np.arange(int(missing.sum()))
    na = len(cluster_a)
    g_count = int(codes.max()) + 1 if codes.size else 0
    return codes[:na], codes[na:], g_count


def _cluster_bca_mean_difference(
    a: np.ndarray,
    b: np.ndarray,
    cluster_a: Sequence[Any],
    cluster_b: Sequence[Any],
    *,
    threshold: float | None,
    n_boot: int,
    alpha: float,
    seed: int,
) -> tuple[float, float, float, float, float | None, np.ndarray] | None:
    """Union-cluster BCa bootstrap for mean(b) - mean(a).

    Resamples clusters jointly across both groups so clusters appearing in both groups preserve
    their cross-period covariance, and applies Efron (1987) BCa bias and cluster-jackknife
    acceleration corrections with matched achieved-significance p-value and TOST p-value
    (Efron & Tibshirani 1993, §15.4). Returns None when too few clusters or too many empty-group
    replicates occur so the caller can fall back to the delta-method cluster SE.
    """
    codes_a, codes_b, g_count = _factorize_pair_clusters(cluster_a, cluster_b)
    if g_count < MIN_CLUSTERS_FOR_BOOT:
        return None
    ya = np.bincount(codes_a, weights=a, minlength=g_count)
    na = np.bincount(codes_a, minlength=g_count).astype(float)
    yb = np.bincount(codes_b, weights=b, minlength=g_count)
    nb = np.bincount(codes_b, minlength=g_count).astype(float)
    tot_ya, tot_na = float(ya.sum()), float(na.sum())
    tot_yb, tot_nb = float(yb.sum()), float(nb.sum())
    if (tot_na - na <= 0).any() or (tot_nb - nb <= 0).any():
        return None  # a single cluster holds an entire group: jackknife undefined

    rng = np.random.default_rng(seed)
    chunk = max(1, _CLUSTER_CHUNK_CELLS // g_count)
    draws_list: list[np.ndarray] = []
    valid_count = 0
    for start in range(0, n_boot, chunk):
        size = min(chunk, n_boot - start)
        idx = rng.integers(0, g_count, (size, g_count))
        sna = na[idx].sum(axis=1)
        snb = nb[idx].sum(axis=1)
        valid = (sna > 0) & (snb > 0)
        valid_count += int(valid.sum())
        if valid.any():
            sa = ya[idx[valid]].sum(axis=1)
            sb = yb[idx[valid]].sum(axis=1)
            draws_list.append(sb / snb[valid] - sa / sna[valid])
    if valid_count / n_boot < 1.0 - MAX_INVALID_BOOT_SHARE or valid_count < 100:
        return None
    boot = np.concatenate(draws_list)
    theta = tot_yb / tot_nb - tot_ya / tot_na
    jack = (tot_yb - yb) / (tot_nb - nb) - (tot_ya - ya) / (tot_na - na)
    influence = jack.mean() - jack

    b_size = boot.size
    share = float((np.sum(boot < theta) + 0.5 * np.sum(boot == theta)) / b_size)
    z0 = float(stats.norm.ppf(min(max(share, 0.5 / b_size), 1.0 - 0.5 / b_size)))
    squares = float(np.sum(influence**2))
    accel = float(np.sum(influence**3) / (6.0 * squares**1.5)) if squares > 0 else 0.0

    def bca_level(z_val: float) -> float:
        shifted = z0 + z_val
        if 1.0 - accel * shifted <= 0:
            return 1.0 if shifted > 0 else 0.0
        return float(stats.norm.cdf(z0 + shifted / (1.0 - accel * shifted)))

    def bca_tail(value: float) -> float:
        below = float((np.sum(boot < value) + 0.5 * np.sum(boot == value)) / b_size)
        q_val = min(max(below, 0.5 / b_size), 1.0 - 0.5 / b_size)
        w = float(stats.norm.ppf(q_val)) - z0
        if 1.0 + accel * w <= 0:
            return 0.0 if w < 0 else 1.0
        return float(stats.norm.cdf(w / (1.0 + accel * w) - z0))

    z_crit = float(stats.norm.isf(alpha / 2))
    ci_low, ci_high = (float(v) for v in np.quantile(boot, [bca_level(-z_crit), bca_level(z_crit)]))
    floor = 1.0 / b_size
    g0 = bca_tail(0.0)
    p_value = max(floor, min(1.0, 2.0 * min(g0, 1.0 - g0)))
    tost_p: float | None = None
    if threshold is not None:
        tost_p = max(floor, bca_tail(-threshold), 1.0 - bca_tail(threshold))
    return float(theta), ci_low, ci_high, float(p_value), tost_p, boot


def _cluster_rate_draws(
    a: np.ndarray,
    b: np.ndarray,
    cluster_a: Sequence[Any],
    cluster_b: Sequence[Any],
    n_boot: int,
    seed: int,
) -> np.ndarray:
    """Cluster-level bootstrap draws of 100 * (rate_b - rate_a) for histogram visualization."""
    codes_a, codes_b, g_count = _factorize_pair_clusters(cluster_a, cluster_b)
    draws_n = min(n_boot, 2000)
    if g_count < 2:
        return np.zeros(draws_n)
    ya = np.bincount(codes_a, weights=a, minlength=g_count)
    na = np.bincount(codes_a, minlength=g_count).astype(float)
    yb = np.bincount(codes_b, weights=b, minlength=g_count)
    nb = np.bincount(codes_b, minlength=g_count).astype(float)
    rng = np.random.default_rng(seed)
    chunk = max(1, _CLUSTER_CHUNK_CELLS // g_count)
    parts: list[np.ndarray] = []
    for start in range(0, draws_n, chunk):
        size = min(chunk, draws_n - start)
        idx = rng.integers(0, g_count, (size, g_count))
        sna = na[idx].sum(axis=1)
        snb = nb[idx].sum(axis=1)
        valid = (sna > 0) & (snb > 0)
        if valid.any():
            sa = ya[idx[valid]].sum(axis=1)
            sb = yb[idx[valid]].sum(axis=1)
            parts.append(100.0 * (sb / snb[valid] - sa / sna[valid]))
    return np.concatenate(parts) if parts else np.zeros(draws_n)


def _rank_biserial_inference(
    a: np.ndarray, b: np.ndarray, u_stat: float, mw_p: float, alpha: float
) -> tuple[float, float, float, float, float | None]:
    """Brunner-Munzel / DeLong inference for rank-biserial r = 2*U/(na*nb) - 1.

    Uses exact O((n_a + n_b) log n) placement counts via binary search without requiring equal
    shapes or variances (DeLong et al. 1988; Brunner & Munzel 2000). The p-value and CI invert
    the same Brunner-Munzel t-statistic so 0 in CI <=> p >= alpha holds exactly. When
    var_theta == 0 under complete separation, pairs the exact Mann-Whitney p-value with a
    consistent finite-sample interval so finite samples never claim zero-width [1, 1] certainty.
    Returns (r, ci_low, ci_high, p_value, df).
    """
    na, nb = a.size, b.size
    theta = u_stat / (na * nb)
    r = 2.0 * theta - 1.0
    a_sorted = np.sort(a)
    b_sorted = np.sort(b)
    vb = (
        0.5
        * (np.searchsorted(a_sorted, b, side="left") + np.searchsorted(a_sorted, b, side="right"))
        / na
    )
    va = (
        nb
        - 0.5
        * (np.searchsorted(b_sorted, a, side="left") + np.searchsorted(b_sorted, a, side="right"))
    ) / nb
    var_a = float(va.var(ddof=1)) / na if na > 1 else 0.0
    var_b = float(vb.var(ddof=1)) / nb if nb > 1 else 0.0
    var_theta = var_a + var_b
    if var_theta <= 0:
        if abs(r) < 1e-12:
            return 0.0, 0.0, 0.0, 1.0, None
        p_clamped = min(max(float(mw_p), 1e-16), 1.0 - 1e-12)
        z_obs = float(stats.norm.isf(p_clamped / 2.0))
        z_crit = float(stats.norm.isf(alpha / 2.0))
        half = (z_crit / z_obs) * abs(r) if z_obs > 0 else 2.0
        lo = max(-1.0, float(r - half)) if r > 0 else -1.0
        hi = 1.0 if r > 0 else min(1.0, float(r + half))
        return float(r), lo, hi, float(mw_p), None
    se_r = 2.0 * math.sqrt(var_theta)
    denom = (var_a**2 / (na - 1) if var_a > 0 else 0.0) + (
        var_b**2 / (nb - 1) if var_b > 0 else 0.0
    )
    df = max(var_theta**2 / denom if denom > 0 else float(na + nb - 2), 1.0)
    t_stat = r / se_r
    p_val = float(2.0 * stats.t.sf(abs(t_stat), df))
    half = float(stats.t.isf(alpha / 2.0, df)) * se_r
    return float(r), max(-1.0, float(r - half)), min(1.0, float(r + half)), p_val, float(df)


def _rank_mde_only(a: np.ndarray, b: np.ndarray, alpha: float) -> float | None:
    """Rank-biserial MDE at 80% power by Noether's (1987) approximation (no observed power)."""
    if alpha >= TARGET_POWER:
        return None
    combined = np.concatenate([a, b])
    total = combined.size
    counts = np.unique(combined, return_counts=True)[1].astype(float)
    spread = total + 1 - float(np.sum(counts**3 - counts)) / (total * (total - 1))
    if spread <= 1e-9:
        return None
    scale = math.sqrt(12 * a.size * b.size / spread)
    needed = 2 * _detectable_shift(alpha) / scale
    return float(needed) if needed <= 1.0 else None


def _design_assumption(design: StudyDesign) -> Assumption:
    if design == "before_after":
        return assumption(
            "Study design (not randomized)",
            False,
            "Before/after comparison across calendar periods: seasonality, month length, "
            "traffic mix, or concurrent events may confound the difference.",
        )
    if design == "observational_groups":
        return assumption(
            "Study design (not randomized)",
            False,
            "Observational group comparison: groups were not randomly assigned, so differences "
            "are descriptive and may reflect confounding or selection bias.",
        )
    return assumption(
        "Study design (randomized)",
        True,
        "Groups come from a randomized assignment column.",
    )


def _design_prefix(design: StudyDesign) -> str:
    if design == "before_after":
        return "Before/after comparison across two calendar periods (not randomized)"
    if design == "randomized":
        return "Randomized comparison across two assignment arms"
    return "Observational comparison across two groups (not randomized)"


def _planning_deff(design_effect: float | None) -> float:
    """Design effect used to shrink n to an effective n for MDE / power planning.

    Kish (1965) effective sample size n_eff = n / deff. Undefined or sub-unit design effects
    (noisy estimates of negative intra-cluster correlation) are floored at 1 so clustering never
    makes planning look more powerful than treating rows as independent.
    """
    if design_effect is None or not math.isfinite(design_effect):
        return 1.0
    return max(1.0, float(design_effect))


def _cluster_mde_text(text: str, cluster_by: str | None) -> str:
    """Append the clustering caveat to an MDE sentence when effective n was used."""
    if cluster_by is None:
        return text
    what = "repeat customers" if cluster_by == "customer_id" else f"clustering by {cluster_by}"
    return f"{text.rstrip('.')}, accounting for {what}."


def _interpret_w5(
    *,
    test_name: str,
    test_label: str,
    names: tuple[str, str],
    design: StudyDesign,
    verdict_model: Verdict,
    excludes_zero: bool,
    groups: tuple[GroupSummary, GroupSummary],
    diff: float,
    relative_lift: float | None,
    prob_superiority: float | None,
    mde_text: str | None,
    power_at_target: PowerAtTarget | None,
    dollar_impact: DollarImpact | None,
    statistics: dict[str, float | None],
    assumptions: list[Assumption],
    notes: str,
    unit: Unit | None,
) -> Interpretation:
    a_name, b_name = (_group_words(name) for name in names)
    ci_level_pct = f"{100 * verdict_model.ci_level:g}%"
    small = min(g.n for g in groups) < SMALL_N
    evidence_level: EvidenceLevel = "randomized" if design == "randomized" else "descriptive"

    if test_name == "two_proportion_z":
        rate_a = f"{groups[0].rate_pct:.2f}%"
        rate_b = f"{groups[1].rate_pct:.2f}%"
        rel_str = f" ({_fmt_signed_pct(relative_lift)})" if relative_lift is not None else ""
        ci_str = (
            f"[{_fmt_signed_pp(verdict_model.ci_low)}, {_fmt_signed_pp(verdict_model.ci_high)}]"
            if verdict_model.ci_low is not None and verdict_model.ci_high is not None
            else ""
        )
        lead = (
            f"{b_name} moved from {rate_a} in {a_name} to {rate_b}"
            if design == "before_after"
            else f"{b_name} was {rate_b} vs {rate_a} in {a_name}"
        )
        summary_sentence = (
            f"{lead}: {_fmt_signed_pp(diff)}{rel_str} ({ci_level_pct} CI {ci_str}, "
            f"{format_p(verdict_model.p_value)})."
        )
    elif test_name == "welch_t":
        mean_a = _minus(format_number(groups[0].mean, unit))
        mean_b = _minus(format_number(groups[1].mean, unit))
        rel_str = f" ({_fmt_signed_pct(relative_lift)})" if relative_lift is not None else ""
        ci_str = (
            f"[{_fmt_signed_metric(verdict_model.ci_low, unit)}, "
            f"{_fmt_signed_metric(verdict_model.ci_high, unit)}]"
            if verdict_model.ci_low is not None and verdict_model.ci_high is not None
            else ""
        )
        lead = (
            f"Mean moved from {mean_a} in {a_name} to {mean_b} in {b_name}"
            if design == "before_after"
            else f"Mean was {mean_b} in {b_name} vs {mean_a} in {a_name}"
        )
        summary_sentence = (
            f"{lead}: {_fmt_signed_metric(diff, unit)}{rel_str} ({ci_level_pct} CI {ci_str}, "
            f"{format_p(verdict_model.p_value)})."
        )
    elif test_name == "quantile_diff":
        med_a = _minus(format_number(groups[0].median, unit))
        med_b = _minus(format_number(groups[1].median, unit))
        rel_str = f" ({_fmt_signed_pct(relative_lift)})" if relative_lift is not None else ""
        ci_str = (
            f"[{_fmt_signed_metric(verdict_model.ci_low, unit)}, "
            f"{_fmt_signed_metric(verdict_model.ci_high, unit)}]"
            if verdict_model.ci_low is not None and verdict_model.ci_high is not None
            else ""
        )
        lead = (
            f"Typical value (median) moved from {med_a} in {a_name} to {med_b} in {b_name}"
            if design == "before_after"
            else f"Typical value (median) was {med_b} in {b_name} vs {med_a} in {a_name}"
        )
        summary_sentence = (
            f"{lead}: {_fmt_signed_metric(diff, unit)}{rel_str} ({ci_level_pct} CI {ci_str}, "
            f"{format_p(verdict_model.p_value)})."
        )
    else:  # mann_whitney_u
        prob_pct = 100.0 * (prob_superiority if prob_superiority is not None else 0.5)
        ci_str = (
            f"[{_minus(f'{verdict_model.ci_low:+.3f}')}, {_minus(f'{verdict_model.ci_high:+.3f}')}]"
            if verdict_model.ci_low is not None and verdict_model.ci_high is not None
            else ""
        )
        summary_sentence = (
            f"A randomly drawn value from {b_name} exceeds one from {a_name} "
            f"{prob_pct:.1f}% of the time (ties count half; rank-biserial r = "
            f"{_minus(f'{diff:+.3f}')}, {ci_level_pct} CI {ci_str}, "
            f"{format_p(verdict_model.p_value)}). Mann-Whitney tests tendency to be larger, "
            "not medians."
        )

    if (
        dollar_impact is not None
        and dollar_impact.ci_low is not None
        and dollar_impact.ci_high is not None
    ):
        summary_sentence += (
            f" Implied monthly impact at {b_name}'s volume: "
            f"{_fmt_signed_metric(dollar_impact.per_month, 'usd')}/mo "
            f"({ci_level_pct} CI {_fmt_signed_metric(dollar_impact.ci_low, 'usd')} to "
            f"{_fmt_signed_metric(dollar_impact.ci_high, 'usd')})."
        )

    thresh_str = (
        _fmt_threshold(verdict_model.threshold, verdict_model.unit)
        if verdict_model.threshold is not None
        else None
    )

    if verdict_model.state == "no_meaningful_change":
        headline = f"No meaningful change between {a_name} and {b_name}"
        if excludes_zero and thresh_str:
            summary_sentence += (
                f" The difference is statistically detectable, but its entire {ci_level_pct} "
                f"interval stays inside the ±{thresh_str} action threshold "
                f"(TOST {format_p(verdict_model.tost_p)})."
            )
        elif thresh_str:
            summary_sentence += (
                f" The entire {ci_level_pct} interval sits inside the ±{thresh_str} "
                f"action threshold (TOST {format_p(verdict_model.tost_p)})."
            )
        action = (
            "No action needed: the data rule out changes large enough to meet "
            "your action threshold."
        )
    elif verdict_model.state == "clear_change":
        if test_name == "mann_whitney_u":
            direction_word = "larger" if diff > 0 else "smaller"
            headline = f"{b_name} tends to be {direction_word} than {a_name}"
        elif design == "randomized":
            direction_word = "increased" if diff > 0 else "decreased"
            headline = f"{b_name} {direction_word} relative to {a_name}"
        else:
            direction_word = "higher" if diff > 0 else "lower"
            headline = f"{b_name} was clearly {direction_word} than {a_name}"
        if design == "before_after":
            action = (
                "The shift exceeds sampling variation, but this is a before/after comparison "
                "(not randomized): check seasonality, traffic mix, and concurrent events before "
                "attributing a cause."
            )
        elif design == "observational_groups":
            action = (
                "The gap exceeds sampling variation, but these groups were not randomly assigned: "
                "investigate confounders or run a controlled experiment before making a causal "
                "claim."
            )
        else:
            action = (
                "The difference exceeds sampling variation under randomized assignment; "
                "evaluate practical size before rollout."
            )
    else:  # inconclusive
        headline = f"Inconclusive: {a_name} vs {b_name} cannot be separated from no change"
        if thresh_str:
            summary_sentence += (
                f" The {ci_level_pct} interval spans both zero and changes beyond ±{thresh_str}, "
                "so the data neither confirm a real move nor rule out a meaningful one."
            )
        else:
            summary_sentence += (
                f" The {ci_level_pct} interval spans zero, so the data cannot rule out no change."
            )
        parts: list[str] = ["Hold off on reacting to this gap alone."]
        if mde_text:
            parts.append(mde_text)
        if power_at_target is not None and power_at_target.n_needed is not None and thresh_str:
            parts.append(
                f"Detecting a ±{thresh_str} move with 80% power would require about "
                f"{power_at_target.n_needed:,} observations per group."
            )
        action = " ".join(parts)

    if small:
        action += (
            f" At least one group has fewer than {SMALL_N} observations: interpret with caution."
        )

    interp = build_interpretation(
        headline=headline[:1].upper() + headline[1:] if headline.startswith("the ") else headline,
        takeaway=summary_sentence[:1].upper() + summary_sentence[1:]
        if summary_sentence.startswith("the ")
        else summary_sentence,
        action=action,
        test=test_label,
        statistics=statistics,
        assumptions=assumptions,
        notes=notes,
    )
    return interp.model_copy(update={"evidence_level": evidence_level})


def run_hypothesis_test(
    a: Sequence[float],
    b: Sequence[float],
    *,
    is_binary: bool | None = None,
    names: tuple[str, str] = ("A", "B"),
    alpha: float = 0.05,
    threshold: float | None = None,
    continuous_method: ContinuousMethod | None = None,
    cluster_a: Sequence[Any] | None = None,
    cluster_b: Sequence[Any] | None = None,
    cluster_by: str | None = None,
    design: StudyDesign = "observational_groups",
    comparison_noun: str = "this comparison",
    dollar_context: DollarImpactContext | None = None,
    n_boot: int = N_BOOT,
    seed: int = SEED,
    unit: Unit | None = None,
    verdict_unit: VerdictUnit | None = None,
) -> HypothesisAnalysis:
    """Wave 5 two-group hypothesis test (docs/stats-audit.md §4.1; API.md Wave 5 pins 1 and 6).

    - No observed power anywhere; reports two-sided 80% MDE (`mde_text`) and `power_at_target`.
    - No pretest-driven test switching: continuous metrics default to `welch_bca` (mean with BCa
      bootstrap CI), with explicit `quantile` (median difference) and `mann_whitney` (stochastic
      dominance) choices.
    - Matched p-values and CIs: Newcombe hybrid score CI + inverted p (or cluster-robust
      delta-method CI + t-test when clustered) for proportions; BCa / cluster-BCa CI + inverted p
      for means; percentile bootstrap CI + inverted p for medians.
    - Three-state verdict + TOST at `alpha / 2` per side when `threshold` is given.
    """
    from app.services import inference  # lazy import avoids circular import with wilson_bounds

    _check_alpha(alpha)
    if n_boot < 100:
        raise ValueError("n_boot must be at least 100")
    if threshold is not None and (not math.isfinite(threshold) or threshold <= 0):
        raise ValueError("threshold must be finite and positive")

    arr_a = to_float_array(a, names[0])
    arr_b = to_float_array(b, names[1])
    if cluster_a is not None and len(cluster_a) != arr_a.size:
        raise ValueError("cluster_a must match the length of group A")
    if cluster_b is not None and len(cluster_b) != arr_b.size:
        raise ValueError("cluster_b must match the length of group B")

    keep_a, keep_b = ~np.isnan(arr_a), ~np.isnan(arr_b)
    values_a, values_b = arr_a[keep_a], arr_b[keep_b]
    n_dropped = int((~keep_a).sum() + (~keep_b).sum())
    if values_a.size < 2 or values_b.size < 2:
        raise InsufficientDataError("each group needs at least two finite observations")

    ca: np.ndarray | None = None
    cb: np.ndarray | None = None
    if cluster_by is not None and cluster_a is not None and cluster_b is not None:
        ca = pd.Series(cluster_a, dtype=object).iloc[np.flatnonzero(keep_a)].to_numpy()
        cb = pd.Series(cluster_b, dtype=object).iloc[np.flatnonzero(keep_b)].to_numpy()

    binary = _is_binary(values_a, values_b) if is_binary is None else is_binary
    if binary and not _is_binary(values_a, values_b):
        raise ValueError("binary hypothesis test requires 0/1 observations")
    if binary and continuous_method is not None:
        raise ValueError("continuous_method is only valid for continuous metrics")
    if binary and threshold is not None and threshold >= 100.0:
        raise ValueError("threshold for a binary rate must be below 100 percentage points")

    na, nb = int(values_a.size), int(values_b.size)
    rng = np.random.default_rng(seed)
    checks: list[Assumption] = [_design_assumption(design)]
    extra_stats: dict[str, float | None] = {}
    power_at_target: PowerAtTarget | None = None
    mde_text: str | None = None
    dollar_impact: DollarImpact | None = None
    clustered_by_out: str | None = None
    method_out: ContinuousMethod | None = None

    if binary:
        ka, kb = int(values_a.sum()), int(values_b.sum())
        p_a, p_b = ka / na, kb / nb
        cohens_h = 2.0 * math.asin(math.sqrt(p_b)) - 2.0 * math.asin(math.sqrt(p_a))
        pooled = (ka + kb) / (na + nb)
        expected_min = min(na, nb) * min(pooled, 1.0 - pooled)
        tost_p: float | None = None
        df_val: float | None = None
        stat_z: float | None = None
        # Effective-n planning (Kish): set only when the cluster-robust SE is in use.
        deff_a = deff_b = 1.0
        power_cluster: str | None = None
        reason_parts = [_design_prefix(design)]

        if ca is not None and cb is not None and cluster_by is not None:
            cr = inference.cluster_ratio_difference(
                values_a, values_b, cluster_a=ca, cluster_b=cb, alpha=alpha
            )
            clustered_by_out = cluster_by
            n_clusters = cr.n_clusters
            max_deff = max(cr.a.design_effect or 1.0, cr.b.design_effect or 1.0)
            extra_stats["n_clusters"] = float(n_clusters)
            extra_stats["design_effect_a"] = cr.a.design_effect
            extra_stats["design_effect_b"] = cr.b.design_effect
            n_anon = int(pd.isna(ca).sum() + pd.isna(cb).sum())

            if cr.se == 0.0:
                prop = inference.proportion_difference(ka, na, kb, nb, alpha=alpha)
                diff_pp = prop.diff_pp
                ci_low, ci_high = prop.ci_low_pp, prop.ci_high_pp
                p_value = prop.p_value
                stat_z = prop.z
                relative_lift = prop.relative_pct
                extra_stats["score_p_value"] = prop.p_value_score
                if threshold is not None:
                    tost_p = inference.tost_proportions(
                        ka, na, kb, nb, threshold, alpha=alpha / 2, method="newcombe"
                    ).p_value
                groups = (
                    _rate_group(names[0], values_a, alpha),
                    _rate_group(names[1], values_b, alpha),
                )
                verdict_method = f"Newcombe score CI (constant outcomes; clustered by {cluster_by})"
                test_label = (
                    f"Two-proportion rate test (Newcombe fallback for identical outcomes; "
                    f"{cluster_by} cluster SE was 0)"
                )
                reason_parts.append(
                    f"using the Newcombe hybrid score interval because outcomes are constant "
                    f"(cluster SE on {cluster_by} is 0)."
                )
                draws = None
                notes = (
                    f"Because all observations within each group are identical, the cluster-robust "
                    f"delta-method SE on {cluster_by} is 0; fell back to the Newcombe hybrid "
                    "score CI and its inverted p-value and TOST so p and CI agree. MDE and target "
                    "power use two-sided Fleiss normal approximations at the group sizes."
                )
            else:
                diff_pp = 100.0 * cr.diff
                se_pp = 100.0 * cr.se
                ci_low, ci_high = 100.0 * cr.ci_low, 100.0 * cr.ci_high
                p_value = cr.p_value
                stat_z = cr.statistic
                df_val = float(cr.df)
                deff_a = _planning_deff(cr.a.design_effect)
                deff_b = _planning_deff(cr.b.design_effect)
                power_cluster = cluster_by
                relative_lift = 100.0 * (p_b / p_a - 1.0) if p_a > 0 else None
                if threshold is not None:
                    tost_p = inference.tost_normal(
                        diff_pp, se_pp, threshold, df=cr.df, alpha=alpha / 2
                    ).p_value

                def _clustered_rate_group(name: str, k: int, n: int, est: Any) -> GroupSummary:
                    if est.se == 0.0:
                        lo_w, hi_w = wilson_bounds(np.array(k), np.array(n), alpha)
                        lo, hi = 100.0 * float(lo_w), 100.0 * float(hi_w)
                    else:
                        lo = max(0.0, 100.0 * est.ci_low)
                        hi = min(100.0, 100.0 * est.ci_high)
                    return GroupSummary(
                        name=name, n=n, ci_low=lo, ci_high=hi, successes=k, rate_pct=100.0 * k / n
                    )

                groups = (
                    _clustered_rate_group(names[0], ka, na, cr.a),
                    _clustered_rate_group(names[1], kb, nb, cr.b),
                )
                verdict_method = f"Cluster-robust delta-method CI, clustered by {cluster_by}"
                test_label = (
                    f"Cluster-robust two-proportion test (delta method, clustered by {cluster_by})"
                )
                reason_parts.append(
                    f"using cluster-robust delta-method standard errors clustered by {cluster_by}."
                )
                draws = _cluster_rate_draws(values_a, values_b, ca, cb, n_boot, seed)
                notes = (
                    f"Confidence interval, p-value, and TOST use the same cluster-robust "
                    f"delta-method estimator clustered by {cluster_by} "
                    f"(t with df = {n_clusters - 1:,}), so p and CI always agree. MDE and target "
                    "power use two-sided Fleiss normal approximations at the effective group "
                    "sizes (n divided by each group's design effect), and the sample size needed "
                    "is scaled up by the design effect."
                )

            anon_note = (
                f" {n_anon:,} rows without a {cluster_by} are treated as singleton clusters."
                if n_anon > 0
                else ""
            )
            checks.append(
                assumption(
                    f"Clustering ({cluster_by})",
                    n_clusters >= SMALL_N,
                    f"Clustered by {cluster_by} ({n_clusters:,} clusters; max design effect "
                    f"{max_deff:.2f}).{anon_note}"
                    + (
                        " Fewer than 30 clusters: t-intervals are approximate."
                        if n_clusters < SMALL_N
                        else ""
                    ),
                )
            )
        else:
            prop = inference.proportion_difference(ka, na, kb, nb, alpha=alpha)
            diff_pp = prop.diff_pp
            ci_low, ci_high = prop.ci_low_pp, prop.ci_high_pp
            p_value = prop.p_value
            stat_z = prop.z
            relative_lift = prop.relative_pct
            extra_stats["score_p_value"] = prop.p_value_score
            if threshold is not None:
                tost_p = inference.tost_proportions(
                    ka, na, kb, nb, threshold, alpha=alpha / 2, method="newcombe"
                ).p_value
            groups = (
                _rate_group(names[0], values_a, alpha),
                _rate_group(names[1], values_b, alpha),
            )
            verdict_method = "Newcombe hybrid score CI & matching test"
            test_label = "Two-proportion score test with Newcombe hybrid score CI"
            reason_parts.append(
                "using the Newcombe hybrid score confidence interval and its matching test."
            )
            checks.append(
                assumption(
                    "Independent observations",
                    True,
                    "No cluster column selected; rows are treated as independent.",
                )
            )
            draws = 100.0 * (
                rng.binomial(nb, p_b, n_boot) / nb - rng.binomial(na, p_a, n_boot) / na
            )
            notes = (
                "Confidence interval, p-value, and TOST invert the same Newcombe hybrid score "
                "interval, so p and CI always agree. Group intervals use the Wilson score method. "
                "The histogram illustrates binomial sampling spread around the observed difference."
            )

        checks.append(
            assumption(
                f"At least {SMALL_N} observations per group",
                min(na, nb) >= SMALL_N,
                f"Group sizes: n = {na:,} ({names[0]}) and n = {nb:,} ({names[1]}).",
            )
        )
        checks.append(
            assumption(
                f"Expected cell counts ≥ {MIN_EXPECTED}",
                expected_min >= MIN_EXPECTED,
                f"Smallest expected cell is {expected_min:.1f}.",
            )
        )
        if n_dropped:
            checks.append(
                assumption("Complete data", False, f"Dropped {n_dropped:,} missing values.")
            )

        reason = " ".join(reason_parts)
        v_res = inference.verdict(
            diff_pp,
            ci_low,
            ci_high,
            threshold,
            p_value=p_value,
            tost_p=tost_p,
            ci_level=1.0 - alpha,
        )
        verdict_model = Verdict(
            state=v_res.state,
            estimate=diff_pp,
            ci_low=ci_low,
            ci_high=ci_high,
            ci_level=1.0 - alpha,
            relative_pct=relative_lift,
            unit="pp",
            threshold=threshold,
            p_value=p_value,
            tost_p=tost_p,
            method=verdict_method,
            basis="rate",
        )

        # Two-sided MDE (80% power) and power at target threshold (NO observed power).
        # Clustered: effective n = n / deff per group (Kish), so n_needed scales with the deff.
        mde_pp: float | None = None
        if 0.0 < p_a < 1.0 and alpha < TARGET_POWER:
            n_eff_a, n_eff_b = na / deff_a, nb / deff_b
            mde_res = inference.proportion_mde(
                p_a, n_eff_a, n_eff_b, alpha=alpha, power=TARGET_POWER
            )
            mde_pp = mde_res.mde
            mde_text = _cluster_mde_text(
                inference.mde_sentence(mde_res, comparison=comparison_noun), power_cluster
            )
            if threshold is not None:
                eff = (
                    threshold
                    if p_a + threshold / 100.0 < 1.0
                    else (-threshold if p_a - threshold / 100.0 > 0.0 else None)
                )
                if eff is not None:
                    pwr = inference.proportion_power(p_a, eff, n_eff_a, n_eff_b, alpha=alpha)
                    try:
                        n_need: int | None = inference.sample_size(
                            lambda n: inference.proportion_power(
                                p_a, eff, n / deff_a, n / deff_b, alpha=alpha
                            ),
                            power=TARGET_POWER,
                        )
                    except ValueError:
                        n_need = None
                    power_at_target = PowerAtTarget(
                        target=threshold, unit="pp", power=pwr, n_needed=n_need
                    )
        elif p_a in (0.0, 1.0):
            mde_text = (
                f"At this volume {comparison_noun} cannot estimate an MDE from a "
                f"{100 * p_a:g}% baseline."
            )

        if (
            dollar_context is not None
            and dollar_context.volume_per_month > 0
            and dollar_context.value_per_unit > 0
        ):
            scale = dollar_context.volume_per_month * dollar_context.value_per_unit / 100.0
            dollar_impact = DollarImpact(
                per_month=diff_pp * scale, ci_low=ci_low * scale, ci_high=ci_high * scale
            )

        group_dicts = [
            {
                "name": g.name,
                "n": g.n,
                "successes": g.successes,
                "rate_pct": g.rate_pct,
                "ci_low": g.ci_low,
                "ci_high": g.ci_high,
            }
            for g in groups
        ]
        # CCR #18: a cluster-robust rate test is referred to t(G - 1), so it reports its own name.
        result_test = (
            "two_proportion_t_clustered" if power_cluster is not None else "two_proportion_z"
        )
        result_dict: dict[str, Any] = {
            "test": result_test,
            "reason": reason,
            "groups": group_dicts,
            "diff_pp": diff_pp,
            "relative_lift_pct": relative_lift,
            "ci_low": ci_low,
            "ci_high": ci_high,
            "z": stat_z,
            "p_value": p_value,
            "alpha": alpha,
            "significant": bool(p_value < alpha),
            "cohens_h": cohens_h,
            "mde_pp": mde_pp,
        }
        charts_dict: dict[str, Any] = {"group_rates": group_dicts}
        if draws is not None:
            counts_hist, edges_hist = np.histogram(draws, bins=30)
            charts_dict["bootstrap_diff_pp"] = {
                "bin_edges": [float(v) for v in edges_hist],
                "counts": [int(v) for v in counts_hist],
            }
        # Cluster-robust statistic is referred to t(G - 1): Statistical Details labels it t. The
        # contract's `result.z` (API.md statlab-hypothesis) keeps carrying the same value.
        statistics: dict[str, float | None] = {
            ("t" if power_cluster is not None else "z"): stat_z,
            "df": df_val,
            "p_value": p_value,
            "tost_p": tost_p,
            "diff_pp": diff_pp,
            "ci_low": ci_low,
            "ci_high": ci_high,
            "relative_lift_pct": relative_lift,
            "cohens_h": cohens_h,
            "mde_pp": mde_pp,
            "power_at_target": power_at_target.power if power_at_target else None,
            **extra_stats,
        }
        interpretation = _interpret_w5(
            test_name="two_proportion_z",
            test_label=test_label,
            names=names,
            design=design,
            verdict_model=verdict_model,
            excludes_zero=v_res.excludes_zero,
            groups=groups,
            diff=diff_pp,
            relative_lift=relative_lift,
            prob_superiority=None,
            mde_text=mde_text,
            power_at_target=power_at_target,
            dollar_impact=dollar_impact,
            statistics=statistics,
            assumptions=checks,
            notes=notes,
            unit=unit,
        )
        return HypothesisAnalysis(
            result=result_dict,
            charts=charts_dict,
            interpretation=interpretation,
            design=design,
            verdict=verdict_model,
            power_at_target=power_at_target,
            mde_text=mde_text,
            dollar_impact=dollar_impact,
            clustered_by=clustered_by_out,
            continuous_method=None,
        )

    # --- Continuous metric (no pretest switching) ---
    method_out = continuous_method or "welch_bca"
    v_unit: VerdictUnit = verdict_unit or (
        {"usd": "usd", "ms": "ms", "pct": "pp"}.get(unit or "", "units")  # type: ignore[arg-type]
    )
    mean_a, mean_b = float(values_a.mean()), float(values_b.mean())
    med_a, med_b = float(np.median(values_a)), float(np.median(values_b))
    sd_a, sd_b = float(values_a.std(ddof=1)), float(values_b.std(ddof=1))
    both_constant = _is_constant(values_a) and _is_constant(values_b)
    pooled_sd = math.sqrt(
        ((na - 1) * values_a.var(ddof=1) + (nb - 1) * values_b.var(ddof=1)) / (na + nb - 2)
    )
    cohens_d = None if both_constant or pooled_sd == 0 else (mean_b - mean_a) / pooled_sd
    skew_a, skew_b = _skew(values_a), _skew(values_b)
    max_skew = max(abs(skew_a), abs(skew_b))

    tost_p = None
    df_val = None
    deff_a = deff_b = 1.0
    power_cluster = None
    stat_val: float | None = None
    stat_key = "t"
    prob_sup: float | None = None
    mde_val: float | None = None
    mde_units: Literal["metric", "rank_biserial"] = "metric"
    effect_key = "cohens_d"
    effect_val: float | None = cohens_d

    if method_out == "welch_bca":
        test_name = "welch_t"
        estimand = "mean_difference"
        basis: VerdictBasis = "mean"
        diff = mean_b - mean_a
        relative_lift = _relative_lift(mean_a, mean_b)

        if not both_constant:
            welch = stats.ttest_ind(values_b, values_a, equal_var=False)
            stat_val = float(welch.statistic)
            _, df_val = _welch_error(values_a, values_b)
            extra_stats["welch_p_value"] = float(welch.pvalue)
        else:
            same = values_a[0] == values_b[0]
            stat_val = 0.0 if same else None

        if ca is not None and cb is not None and cluster_by is not None:
            cr = inference.cluster_ratio_difference(
                values_a, values_b, cluster_a=ca, cluster_b=cb, alpha=alpha
            )
            clustered_by_out = cluster_by
            n_clusters = cr.n_clusters
            max_deff = max(cr.a.design_effect or 1.0, cr.b.design_effect or 1.0)
            extra_stats["n_clusters"] = float(n_clusters)
            extra_stats["design_effect_a"] = cr.a.design_effect
            extra_stats["design_effect_b"] = cr.b.design_effect
            extra_stats["cluster_t"] = cr.statistic
            df_val = float(cr.df)
            stat_val = cr.statistic
            if not both_constant:
                deff_a = _planning_deff(cr.a.design_effect)
                deff_b = _planning_deff(cr.b.design_effect)
                power_cluster = cluster_by

            if both_constant:
                ci_low = ci_high = diff
                p_value = 1.0 if diff == 0 else 0.0
                if threshold is not None:
                    tost_p = 0.0 if abs(diff) < threshold else 1.0
                draws = None
                verdict_method = f"Constant groups (clustered by {cluster_by})"
                test_label = f"Mean comparison (constant groups; clustered by {cluster_by})"
                reason = (
                    f"{_design_prefix(design)} on group means (both groups are constant; "
                    f"clustered by {cluster_by})."
                )
                notes = (
                    "Both groups have zero within-group variance, so the mean difference is "
                    "exact with zero width."
                )
            else:
                cbca = _cluster_bca_mean_difference(
                    values_a,
                    values_b,
                    ca,
                    cb,
                    threshold=threshold,
                    n_boot=n_boot,
                    alpha=alpha,
                    seed=seed,
                )
                if cbca is not None:
                    diff, ci_low, ci_high, p_value, tost_p, draws = cbca
                    verdict_method = f"Cluster-level BCa bootstrap CI, clustered by {cluster_by}"
                    test_label = (
                        f"Welch mean comparison with cluster-level BCa bootstrap CI "
                        f"(clustered by {cluster_by})"
                    )
                    reason = (
                        f"{_design_prefix(design)} on group means using cluster-level BCa "
                        f"bootstrap (clustered by {cluster_by}; no pretest switching)."
                    )
                    notes = (
                        f"CI, p-value, and TOST invert the same cluster-level BCa bootstrap "
                        f"interval (clustered by {cluster_by}, {n_clusters:,} clusters), so p "
                        "and CI agree. MDE and target power use the Welch normal approximation "
                        "at the effective group sizes (n divided by each group's design effect)."
                    )
                else:
                    diff, ci_low, ci_high, p_value = cr.diff, cr.ci_low, cr.ci_high, cr.p_value
                    if threshold is not None:
                        if cr.se > 0:
                            tost_p = inference.tost_normal(
                                diff, cr.se, threshold, df=cr.df, alpha=alpha / 2
                            ).p_value
                        else:
                            tost_p = 0.0 if abs(diff) < threshold else 1.0
                    draws = None
                    verdict_method = f"Cluster-robust delta-method CI, clustered by {cluster_by}"
                    test_label = (
                        f"Cluster-robust mean comparison (delta method, clustered by {cluster_by})"
                    )
                    reason = (
                        f"{_design_prefix(design)} on group means using cluster-robust "
                        f"delta-method standard errors (clustered by {cluster_by}; fallback "
                        "because too few clusters for cluster BCa bootstrap)."
                    )
                    notes = (
                        f"CI, p-value, and TOST use the same cluster-robust delta-method "
                        f"t-estimator clustered by {cluster_by} (df = {cr.df:,}), so p and CI "
                        "agree. Cluster-level BCa bootstrap requires at least 20 clusters. MDE "
                        "and target power use the Welch normal approximation at the effective "
                        "group sizes (n divided by each group's design effect)."
                    )
            groups = (
                _continuous_group(names[0], values_a, (cr.a.ci_low, cr.a.ci_high)),
                _continuous_group(names[1], values_b, (cr.b.ci_low, cr.b.ci_high)),
            )
            checks.append(
                assumption(
                    f"Clustering ({cluster_by})",
                    n_clusters >= SMALL_N,
                    f"Clustered by {cluster_by} ({n_clusters:,} clusters; max design effect "
                    f"{max_deff:.2f})."
                    + (
                        " Fewer than 30 clusters: cluster-robust intervals are approximate."
                        if n_clusters < SMALL_N
                        else ""
                    ),
                )
            )
        else:
            if both_constant:
                ci_low = ci_high = diff
                p_value = 1.0 if diff == 0 else 0.0
                if threshold is not None:
                    tost_p = 0.0 if abs(diff) < threshold else 1.0
                draws = np.full(n_boot, diff)
            else:
                bca = inference.bca_mean_difference(
                    values_a,
                    values_b,
                    threshold=threshold,
                    n_boot=n_boot,
                    alpha=alpha,
                    seed=seed,
                )
                diff, ci_low, ci_high = bca.estimate, bca.ci_low, bca.ci_high
                p_value = float(bca.p_value) if bca.p_value is not None else 1.0
                tost_p = bca.tost_p
                draws = _bootstrap_difference(
                    values_a, values_b, np.mean, n_boot, np.random.default_rng(seed)
                )

            def _bca_group_ci(vals: np.ndarray) -> tuple[float, float]:
                if vals.size >= 3 and not _is_constant(vals):
                    bi = inference.bca_mean(vals, n_boot=min(n_boot, 2000), alpha=alpha, seed=seed)
                    return bi.ci_low, bi.ci_high
                return _mean_interval(vals, alpha)

            groups = (
                _continuous_group(names[0], values_a, _bca_group_ci(values_a)),
                _continuous_group(names[1], values_b, _bca_group_ci(values_b)),
            )
            verdict_method = "BCa bootstrap CI & matched test on the mean"
            test_label = "Welch mean comparison with BCa bootstrap CI"
            checks.append(
                assumption(
                    "Independent observations",
                    True,
                    "No cluster column selected; rows are treated as independent.",
                )
            )
            reason = (
                f"{_design_prefix(design)} on group means using Welch / BCa bootstrap "
                "(heavy-tail aware; no pretest switching)."
            )
            notes = (
                "CI, p-value, and TOST invert the same seeded BCa bootstrap interval (Efron & "
                "Tibshirani §15.4), so p and CI agree. Welch's parametric t-statistic and p-value "
                "are shown alongside for reference. MDE and target power use Welch's approximation."
            )

        checks.append(
            assumption(
                f"At least {SMALL_N} observations per group",
                min(na, nb) >= SMALL_N,
                f"Group sizes: n = {na:,} ({names[0]}) and n = {nb:,} ({names[1]}).",
            )
        )
        checks.append(
            assumption(
                "Tail shape & skewness",
                max_skew <= SKEW_LIMIT,
                f"Sample skewness is {_minus(f'{skew_a:.2f}')} ({names[0]}) and "
                f"{_minus(f'{skew_b:.2f}')} ({names[1]}). "
                + (
                    "Heavy skew: BCa adjusts for skewness, and checking the Median (Quantile) "
                    "method shows whether typical values moved the same way."
                    if max_skew > SKEW_LIMIT
                    else "Mild or moderate skew; BCa bootstrap is well-suited for the mean."
                ),
            )
        )
        checks.append(
            assumption(
                "Unequal spread",
                True,
                f"Group SDs are {format_number(sd_a, unit)} and {format_number(sd_b, unit)}; "
                "Welch and BCa bootstrap do not require equal variances.",
            )
        )

        # MDE and power at target for means (NO observed power).
        # Clustered: effective n = n / deff per group (Kish), so n_needed scales with the deff.
        if sd_a > 0 and sd_b > 0 and alpha < TARGET_POWER:
            n_eff_a, n_eff_b = na / deff_a, nb / deff_b
            mde_res = inference.mean_mde(
                sd_a,
                n_eff_a,
                n_eff_b,
                sd_b=sd_b,
                baseline=mean_a if mean_a != 0 else None,
                alpha=alpha,
                power=TARGET_POWER,
            )
            mde_val = mde_res.mde
            mde_text = _cluster_mde_text(
                inference.mde_sentence(mde_res, comparison=comparison_noun, unit=unit),
                power_cluster,
            )
            if threshold is not None:
                pwr = inference.mean_power(
                    threshold, sd_a, n_eff_a, n_eff_b, sd_b=sd_b, alpha=alpha
                )
                try:
                    n_need = inference.sample_size(
                        lambda n: inference.mean_power(
                            threshold, sd_a, n / deff_a, n / deff_b, sd_b=sd_b, alpha=alpha
                        ),
                        power=TARGET_POWER,
                    )
                except ValueError:
                    n_need = None
                power_at_target = PowerAtTarget(
                    target=threshold, unit=v_unit, power=pwr, n_needed=n_need
                )

        if dollar_context is not None and dollar_context.volume_per_month > 0:
            vol = dollar_context.volume_per_month * dollar_context.value_per_unit
            dollar_impact = DollarImpact(
                per_month=diff * vol, ci_low=ci_low * vol, ci_high=ci_high * vol
            )

    elif method_out == "quantile":
        test_name = "quantile_diff"
        estimand = "median_difference"
        basis = "median"
        stat_key = "t"
        stat_val = None
        effect_key = "cohens_d"
        effect_val = cohens_d
        relative_lift = _relative_lift(med_a, med_b)

        qd = inference.quantile_difference(
            values_a,
            values_b,
            q=0.5,
            threshold=threshold,
            n_boot=n_boot,
            alpha=alpha,
            seed=seed,
        )
        diff, ci_low, ci_high = qd.estimate, qd.ci_low, qd.ci_high
        p_value = float(qd.p_value) if qd.p_value is not None else 1.0
        tost_p = qd.tost_p
        draws = _bootstrap_difference(
            values_a, values_b, np.median, n_boot, np.random.default_rng(seed)
        )
        groups = (
            _continuous_group(names[0], values_a, _median_interval(values_a, alpha)),
            _continuous_group(names[1], values_b, _median_interval(values_b, alpha)),
        )
        verdict_method = "Percentile bootstrap CI & matched test on the median"
        test_label = "Quantile (median) difference with percentile bootstrap CI"
        reason = (
            f"{_design_prefix(design)} comparing typical values (medians) using a percentile "
            "bootstrap interval (user-selected quantile method)."
        )
        if cluster_by is not None:
            checks.append(
                assumption(
                    f"Independence (clustering on {cluster_by} not applied)",
                    False,
                    f"The median bootstrap treats rows as independent; repeat rows within "
                    f"{cluster_by} are not clustered here.",
                )
            )
        else:
            checks.append(
                assumption(
                    "Independent observations",
                    True,
                    "No cluster column selected; rows are treated as independent.",
                )
            )
        checks.append(
            assumption(
                f"At least {SMALL_N} observations per group",
                min(na, nb) >= SMALL_N,
                f"Group sizes: n = {na:,} ({names[0]}) and n = {nb:,} ({names[1]}).",
            )
        )
        checks.append(
            assumption(
                "Estimand (typical value)",
                True,
                "Compares group medians (50th percentile), which are resistant to extreme outliers "
                "but do not add up to total revenue.",
            )
        )
        notes = (
            "CI, p-value, and TOST invert the same percentile bootstrap distribution of the median "
            "difference (floored at 1/n_boot). Group intervals use distribution-free order "
            "statistics. Parametric MDE/power is omitted because median variance depends on the "
            "unknown density at the median."
        )

    else:  # mann_whitney
        test_name = "mann_whitney_u"
        estimand = "stochastic_dominance"
        basis = "rate"
        v_unit = "units"
        stat_key = "u"
        effect_key = "rank_biserial"
        mde_units = "rank_biserial"
        # Thresholds are in metric units; Mann-Whitney operates on rank-biserial dominance.
        threshold = None

        if both_constant and values_a[0] == values_b[0]:
            u_stat, mw_p = na * nb / 2.0, 1.0
        else:
            u_stat, mw_p = _rank_test(values_a, values_b, seed)
        stat_val = u_stat
        prob_sup = u_stat / (na * nb)
        diff, ci_low, ci_high, p_value, df_val = _rank_biserial_inference(
            values_a, values_b, u_stat, mw_p, alpha
        )
        effect_val = diff
        relative_lift = None
        extra_stats["prob_superiority"] = prob_sup
        extra_stats["mann_whitney_p"] = mw_p
        extra_stats["cohens_d"] = cohens_d
        groups = (
            _continuous_group(names[0], values_a, _median_interval(values_a, alpha)),
            _continuous_group(names[1], values_b, _median_interval(values_b, alpha)),
        )
        mde_val = _rank_mde_only(values_a, values_b, alpha)
        if mde_val is not None:
            mde_text = (
                f"At this volume {comparison_noun} can reliably detect a rank-biserial tendency "
                f"of {format_number(mde_val)} ({50 * (1 + mde_val):.0f}% vs 50% chance a "
                f"{names[1]} value exceeds {names[0]})."
            )
        draws = None

        verdict_method = "Brunner-Munzel / DeLong rank-ordering test & CI on rank-biserial r"
        test_label = "Mann-Whitney / Brunner-Munzel rank test (stochastic dominance, two-sided)"
        reason = (
            f"{_design_prefix(design)} testing whether one group tends to have larger values than "
            "the other (user-selected Mann-Whitney / Brunner-Munzel rank test; does not compare "
            "medians)."
        )
        if cluster_by is not None:
            checks.append(
                assumption(
                    f"Independence (clustering on {cluster_by} not applied)",
                    False,
                    f"Rank tests assume independent rows; repeat rows within {cluster_by} "
                    "are not clustered here.",
                )
            )
        else:
            checks.append(
                assumption(
                    "Independent observations",
                    True,
                    "No cluster column selected; rows are treated as independent.",
                )
            )
        checks.append(
            assumption(
                f"At least {SMALL_N} observations per group",
                min(na, nb) >= SMALL_N,
                f"Group sizes: n = {na:,} ({names[0]}) and n = {nb:,} ({names[1]}).",
            )
        )
        checks.append(
            assumption(
                "Estimand (tends to be larger)",
                True,
                "Tests stochastic dominance P(B > A) + 0.5·P(B = A) ≠ 0.5, not equality of "
                "medians or means. Metric-unit action thresholds and dollar impact do not apply.",
            )
        )
        notes = (
            "Tests whether a randomly drawn observation from Group B tends to exceed one from "
            "Group A (rank-biserial r = 2·U/(n_A·n_B) − 1). Both the p-value and the CI invert "
            "the heteroscedastic Brunner-Munzel / DeLong structural-components estimator so p and "
            "CI agree even under unequal variances (the classical Mann-Whitney U p-value is shown "
            "alongside for reference). MDE uses Noether's approximation."
        )

    if n_dropped:
        checks.append(assumption("Complete data", False, f"Dropped {n_dropped:,} missing values."))

    v_res = inference.verdict(
        diff, ci_low, ci_high, threshold, p_value=p_value, tost_p=tost_p, ci_level=1.0 - alpha
    )
    verdict_model = Verdict(
        state=v_res.state,
        estimate=diff,
        ci_low=ci_low,
        ci_high=ci_high,
        ci_level=1.0 - alpha,
        relative_pct=relative_lift,
        unit=v_unit,
        threshold=threshold,
        p_value=p_value,
        tost_p=tost_p,
        method=verdict_method,
        basis=basis,
    )

    group_dicts = [
        {
            "name": g.name,
            "n": g.n,
            "mean": g.mean,
            "median": g.median,
            "sd": g.sd,
            "ci_low": g.ci_low,
            "ci_high": g.ci_high,
        }
        for g in groups
    ]
    result_dict = {
        "test": test_name,
        "reason": reason,
        "estimand": estimand,
        "groups": group_dicts,
        "diff": diff,
        "relative_lift_pct": relative_lift,
        "ci_low": ci_low,
        "ci_high": ci_high,
        stat_key: stat_val,
        "df": df_val,
        "p_value": p_value,
        "alpha": alpha,
        "significant": bool(p_value < alpha),
        effect_key: effect_val,
        "mde": mde_val,
        "mde_units": mde_units,
    }
    if prob_sup is not None:
        result_dict["prob_superiority"] = prob_sup
    charts_dict = {"group_summaries": group_dicts}
    if draws is not None:
        counts_hist, edges_hist = np.histogram(draws, bins=30)
        charts_dict["bootstrap_diff"] = {
            "bin_edges": [float(v) for v in edges_hist],
            "counts": [int(v) for v in counts_hist],
        }
    statistics = {
        stat_key: stat_val,
        "df": df_val,
        "p_value": p_value,
        "tost_p": tost_p,
        "diff": diff,
        "ci_low": ci_low,
        "ci_high": ci_high,
        "relative_lift_pct": relative_lift,
        effect_key: effect_val,
        "mde": mde_val,
        "power_at_target": power_at_target.power if power_at_target else None,
        **extra_stats,
    }
    interpretation = _interpret_w5(
        test_name=test_name,
        test_label=test_label,
        names=names,
        design=design,
        verdict_model=verdict_model,
        excludes_zero=v_res.excludes_zero,
        groups=groups,
        diff=diff,
        relative_lift=relative_lift,
        prob_superiority=prob_sup,
        mde_text=mde_text,
        power_at_target=power_at_target,
        dollar_impact=dollar_impact,
        statistics=statistics,
        assumptions=checks,
        notes=notes,
        unit=unit,
    )
    return HypothesisAnalysis(
        result=result_dict,
        charts=charts_dict,
        interpretation=interpretation,
        design=design,
        verdict=verdict_model,
        power_at_target=power_at_target,
        mde_text=mde_text,
        dollar_impact=dollar_impact,
        clustered_by=clustered_by_out,
        continuous_method=method_out,
    )
