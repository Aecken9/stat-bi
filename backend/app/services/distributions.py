"""Shape of a numeric metric: summaries, trim sensitivity, plot payloads and IQR outliers.

Missing values are dropped. Trimmed means cut the given percent from *each* tail (API.md).
"""

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

import numpy as np
from scipy import stats

from app.schemas import DistributionSummary, Interpretation, Outlier, SensitivityPoint
from app.services import InsufficientDataError, finite_values, to_float_array
from app.services.interpret import Unit, assumption, build_interpretation, format_number

MIN_N = 3
MIN_SHAPE_N = 30  # below this, a calm skewness value says little about the shape
SKEWED = 1.0  # |skewness| above this: report the median next to the mean
ZERO_MEAN_SHIFT_SD = 0.05  # with a zero mean, a trimming shift above this many SDs is material


@dataclass(frozen=True)
class Description:
    """`summary.kurtosis` is excess kurtosis; skew and kurtosis use the biased (moment) form."""

    summary: DistributionSummary
    sd: float
    q1: float
    q3: float
    n_missing: int
    interpretation: Interpretation


@dataclass(frozen=True)
class TrimSensitivity:
    points: list[SensitivityPoint]
    max_change_pct: float | None
    interpretation: Interpretation


@dataclass(frozen=True)
class HistogramPayload:
    """When `overflow`, the last bin collects everything above the 99th percentile."""

    bin_edges: list[float]
    counts: list[int]
    overflow: bool
    interpretation: Interpretation


@dataclass(frozen=True)
class KdePayload:
    x: list[float]
    density: list[float]
    bandwidth: float
    interpretation: Interpretation


@dataclass(frozen=True)
class QqPayload:
    """Standard normal quantiles against sample quantiles; `correlation` is 1 for normal data."""

    theoretical: list[float]
    sample: list[float]
    correlation: float | None
    interpretation: Interpretation


@dataclass(frozen=True)
class IqrOutliers:
    """Outliers sorted from the largest value down."""

    q1: float
    q3: float
    lower_fence: float
    upper_fence: float
    outliers: list[Outlier]
    n: int
    share_pct: float
    interpretation: Interpretation


def _sample_check(n: int):
    return assumption("At least 30 observations", n >= 30, f"n = {n}.")


def _skew(values: np.ndarray) -> float:
    return 0.0 if np.ptp(values) == 0 else float(stats.skew(values))


def _check_trim(trim_pct: float) -> None:
    if not 0 <= trim_pct < 50:
        raise ValueError("trim_pct must be at least 0 and below 50")


def _share_text(part: int, whole: int) -> str:
    """A share to one decimal that never rounds a mixed column to none or all."""
    pct = 100 * part / whole
    if 0 < pct < 0.1:
        return "<0.1%"
    if 99.9 < pct < 100:
        return ">99.9%"
    return f"{pct:.1f}%"


def describe(x: Sequence[float], trim_pct: float = 5.0, *, unit: Unit | None = None) -> Description:
    """Mean, median, trimmed mean (5% per tail by default), skewness and excess kurtosis."""
    _check_trim(trim_pct)
    values = finite_values(x, "x", minimum=MIN_N)
    constant = bool(np.ptp(values) == 0)
    summary = DistributionSummary(
        mean=float(values.mean()),
        median=float(np.median(values)),
        trimmed_mean=float(stats.trim_mean(values, trim_pct / 100)),
        skew=_skew(values),
        kurtosis=0.0 if constant else float(stats.kurtosis(values)),
        n=int(values.size),
    )
    q1, q3 = (float(v) for v in np.percentile(values, [25, 75]))
    sd = float(values.std(ddof=1))
    skewed = abs(summary.skew) > SKEWED
    flag = not constant and bool(np.isin(values, (0.0, 1.0)).all())
    if constant:
        headline = "Every observation has the same value"
        action = "Check the metric and filters; there is no spread to analyse."
    elif flag:
        ones = int(values.sum())
        headline = f"{_share_text(ones, summary.n)} of values are 1 ({ones:,} of {summary.n:,})"
        action = "Report that rate with its counts; a median or trimmed mean says little about 0/1."
        if summary.n < MIN_SHAPE_N:
            action += " So few rows cannot pin the rate down."
    elif skewed:
        if math.isclose(summary.mean, summary.median, rel_tol=1e-9, abs_tol=1e-9 * sd):
            headline = "The distribution is strongly skewed, though mean and median agree"
        else:
            side = "overstates" if summary.mean > summary.median else "understates"
            headline = f"The mean {side} a typical value"
        action = "Report the median or a trimmed mean next to the mean, and inspect the tail."
    elif values.size < MIN_SHAPE_N:
        headline = "Too few observations to judge the shape of the distribution"
        action = "Show the individual values and quote the median next to the mean."
    else:
        headline = "The mean is a fair summary of a typical value"
        action = "The mean can be reported as is."
    n_missing = len(x) - values.size
    trimmed = (
        f", {trim_pct:g}% trimmed mean {format_number(summary.trimmed_mean, unit)}"
        if trim_pct > 0
        else ""
    )
    interpretation = build_interpretation(
        headline=headline,
        takeaway=(
            f"Mean {format_number(summary.mean, unit)}, "
            f"median {format_number(summary.median, unit)}{trimmed} over "
            f"{summary.n:,} observations."
        ),
        action=action,
        test="Distribution diagnostics with a trimmed mean",
        statistics={
            "mean": summary.mean,
            "median": summary.median,
            "trimmed_mean": summary.trimmed_mean,
            "skew": summary.skew,
            "kurtosis": summary.kurtosis,
            "sd": sd,
            "n": summary.n,
        },
        assumptions=[
            assumption(
                "Roughly symmetric",
                not skewed and not constant,
                "No variation." if constant else f"Skewness {summary.skew:.2f}.",
            ),
            _sample_check(summary.n),
        ],
        notes="Trimmed means cut the stated percent from each tail. Kurtosis is excess kurtosis.",
    )
    return Description(summary, sd, q1, q3, int(n_missing), interpretation)


def trim_sensitivity(
    x: Sequence[float], trim_pcts: Sequence[float] = (0, 1, 2, 3, 4, 5), *, unit: Unit | None = None
) -> TrimSensitivity:
    """The mean after trimming each percentage from both tails (0% is the plain mean)."""
    if len(trim_pcts) == 0:
        raise ValueError("trim_pcts must not be empty")
    for pct in trim_pcts:
        _check_trim(pct)
        if pct > 5:
            raise ValueError("trim percentages above 5 are outside the API contract")
    values = finite_values(x, "x", minimum=MIN_N)
    points = [
        SensitivityPoint(trim_pct=float(p), mean=float(stats.trim_mean(values, p / 100)))
        for p in trim_pcts
    ]
    base = float(values.mean())
    sd = float(values.std(ddof=1))
    heaviest = max(points, key=lambda point: point.trim_pct)
    # A mean that is zero up to rounding has no meaningful percent change.
    zero_mean = abs(base) <= 1e-12 * float(np.abs(values).max())
    change = None if zero_mean else 100 * (heaviest.mean - base) / abs(base)
    if change is None:
        sensitive = abs(heaviest.mean - base) > ZERO_MEAN_SHIFT_SD * sd
    else:
        sensitive = abs(change) > 10
    untested = heaviest.trim_pct > 0 and int(heaviest.trim_pct / 100 * values.size) == 0
    if untested:
        headline = "Too few observations for trimming to remove any value"
        action = "Compare the mean with the median, and inspect the largest values."
    elif sensitive:
        headline = "The mean depends heavily on the most extreme values"
        action = "Report the trimmed mean or median, and review the extreme records separately."
    else:
        headline = "The mean is stable when extreme values are trimmed"
        action = "Trimming does not change the story told by the plain mean."
    interpretation = build_interpretation(
        headline=headline,
        takeaway=(
            f"The mean is {format_number(base, unit)}; "
            f"trimming {heaviest.trim_pct:g}% from each tail "
            f"gives {format_number(heaviest.mean, unit)}"
            + (
                f" (no percent change from a zero mean; the shift is "
                f"{0.0 if sd == 0 else abs(heaviest.mean - base) / sd:.2f} standard deviations)."
                if change is None
                else f" ({change:+.1f}%)."
            )
        ),
        action=action,
        test="Trimmed-mean sensitivity",
        statistics={"mean": base, "trimmed_mean": heaviest.mean, "change_pct": change},
        assumptions=[_sample_check(int(values.size))],
        notes="A trim removes floor(percent x n) observations from each tail.",
    )
    return TrimSensitivity(points, change, interpretation)


def _plot_interpretation(headline: str, takeaway: str, test: str, statistics: dict, n: int):
    return build_interpretation(
        headline=headline,
        takeaway=takeaway,
        action="Read this chart together with the mean, median and trimmed mean.",
        test=test,
        statistics=statistics,
        assumptions=[_sample_check(n)],
    )


def histogram_payload(
    x: Sequence[float], bins: int = 30, *, unit: Unit | None = None
) -> HistogramPayload:
    """Equal-width bins up to the 99th percentile, then one overflow bin up to the maximum."""
    if bins < 1:
        raise ValueError("bins must be positive")
    values = finite_values(x, "x")
    low, high = float(values.min()), float(values.max())
    cap = float(np.quantile(values, 0.99))
    overflow = low < cap < high
    if low == high:
        edges = np.array([low - 0.5, high + 0.5])
    elif overflow:
        edges = np.append(np.linspace(low, cap, bins + 1), high)
    else:
        edges = np.linspace(low, high, bins + 1)
    counts, edges = np.histogram(values, bins=edges)
    interpretation = _plot_interpretation(
        "How often each range of values occurs",
        f"Values run from {format_number(low, unit)} to {format_number(high, unit)}."
        + (
            f" The last bar gathers everything above {format_number(cap, unit)}."
            if overflow
            else ""
        ),
        "Histogram",
        {"min": low, "max": high, "p99": cap, "n": values.size},
        int(values.size),
    )
    return HistogramPayload(edges.tolist(), counts.tolist(), overflow, interpretation)


def kde_payload(x: Sequence[float], points: int = 100) -> KdePayload:
    """Gaussian kernel density from the minimum to the 99th percentile.

    Bandwidth is Silverman's rule of thumb, 0.9 * min(sd, IQR/1.34) * n^(-1/5), so a few extreme
    values do not flatten the curve. A constant sample yields an empty curve.
    """
    if points < 2:
        raise ValueError("points must be at least 2")
    values = finite_values(x, "x", minimum=MIN_N)
    sd = float(values.std(ddof=1))
    bandwidth = 0.0
    grid = density = np.array([])
    if np.ptp(values) > 0:
        iqr = float(np.subtract(*np.percentile(values, [75, 25])))
        spread = min(sd, iqr / 1.34) if iqr > 0 else sd
        bandwidth = 0.9 * spread * values.size ** (-0.2)
        low, high = float(values.min()), float(np.quantile(values, 0.99))
        if high <= low:
            high = float(values.max())
        grid = np.linspace(low, high, points)
        density = stats.gaussian_kde(values, bw_method=bandwidth / sd)(grid)
    skew = _skew(values)
    if not grid.size:
        shape = "Every value is identical, so there is no curve to draw."
    elif skew > 0.5:
        shape = "Peaks mark the most common values; the longer tail is on the right (high values)."
    elif skew < -0.5:
        shape = "Peaks mark the most common values; the longer tail is on the left (low values)."
    else:
        shape = "Peaks mark the most common values; neither tail clearly dominates."
    interpretation = _plot_interpretation(
        "Smoothed shape of the distribution" if grid.size else "No spread to smooth",
        shape,
        "Gaussian kernel density estimate",
        {"bandwidth": bandwidth, "n": values.size},
        int(values.size),
    )
    return KdePayload(grid.tolist(), density.tolist(), bandwidth, interpretation)


def qq_payload(x: Sequence[float], points: int = 99) -> QqPayload:
    """Normal Q-Q points at probabilities (i - 0.5) / m, with m = min(points, n)."""
    if points < 2:
        raise ValueError("points must be at least 2")
    values = finite_values(x, "x", minimum=MIN_N)
    m = min(points, values.size)
    probabilities = (np.arange(1, m + 1) - 0.5) / m
    theoretical = stats.norm.ppf(probabilities)
    sample = np.quantile(values, probabilities)
    correlation = None if np.ptp(sample) == 0 else float(np.corrcoef(theoretical, sample)[0, 1])
    # The plotted quantiles skip the far tails, so check the moments of the full sample too.
    normal = (
        correlation is not None
        and correlation > 0.98
        and abs(_skew(values)) < 0.5
        and abs(float(stats.kurtosis(values))) < 1
    )
    if correlation is None:
        headline = "No spread to compare with a normal distribution"
    elif values.size < MIN_SHAPE_N:
        headline = "Too few observations to judge normality"
    elif normal:
        headline = "No strong departure from a normal distribution"
    else:
        headline = "The data depart from a normal distribution"
    interpretation = _plot_interpretation(
        headline,
        "Bends away from a straight line show skew or heavy tails.",
        "Normal quantile-quantile plot",
        {"correlation": correlation, "n": values.size},
        int(values.size),
    )
    return QqPayload(theoretical.tolist(), sample.tolist(), correlation, interpretation)


def iqr_outliers(
    x: Sequence[float],
    ids: Sequence[int | str] | None = None,
    *,
    k: float = 1.5,
    side: Literal["upper", "lower", "both"] = "upper",
    unit: Unit | None = None,
) -> IqrOutliers:
    """Values beyond Tukey's fences, Q1 - k*IQR and Q3 + k*IQR (upper fence only by default).

    `ids` aligns with `x` including its missing entries; positions are used when it is omitted.
    """
    if side not in ("upper", "lower", "both") or k < 0:
        raise ValueError("side must be upper, lower or both, and k non-negative")
    raw = to_float_array(x, "x")
    labels = list(range(raw.size)) if ids is None else list(ids)
    if len(labels) != raw.size:
        raise ValueError("ids must align with x")
    keep = ~np.isnan(raw)
    values = raw[keep]
    if values.size < MIN_N:
        raise InsufficientDataError(f"outlier detection needs at least {MIN_N} values")
    q1, q3 = (float(v) for v in np.percentile(values, [25, 75]))
    lower, upper = q1 - k * (q3 - q1), q3 + k * (q3 - q1)
    flagged = np.zeros(raw.size, dtype=bool)
    if side in ("upper", "both"):
        flagged |= keep & (raw > upper)
    if side in ("lower", "both"):
        flagged |= keep & (raw < lower)
    positions = np.flatnonzero(flagged)
    positions = positions[np.argsort(-raw[positions], kind="stable")]
    outliers = [
        Outlier(
            id=int(labels[i]) if isinstance(labels[i], (int, np.integer)) else str(labels[i]),
            value=float(raw[i]),
        )
        for i in positions
    ]
    share = 100 * len(outliers) / values.size
    total = float(values.sum())
    value_share = None if total == 0 else 100 * float(raw[positions].sum()) / total
    fence = {"upper": "upper fence", "lower": "lower fence", "both": "fences"}[side]
    interpretation = build_interpretation(
        headline=(
            f"{len(outliers):,} observations lie beyond the {fence}"
            if outliers
            else f"No observations lie beyond the {fence}"
        ),
        takeaway=(
            f"{share:.1f}% of {values.size:,} observations are flagged"
            + (
                "."
                if value_share is None or (values < 0).any()
                else f" and hold {value_share:.1f}% of the total."
            )
        ),
        action=(
            "Check whether these are errors, a separate customer segment, or ordinary tail."
            if outliers
            else "No follow-up is needed for this check."
        ),
        test=f"Tukey fences ({k:g} x IQR, {side})",
        statistics={
            "lower_fence": lower,
            "upper_fence": upper,
            "n_outliers": len(outliers),
            "outlier_share_pct": share,
        },
        assumptions=[
            assumption(
                "Non-zero interquartile range",
                q3 > q1,
                f"IQR = {format_number(q3 - q1, unit)}.",
            )
        ],
        notes="A flag is a prompt to look, not proof of an error; skewed data flag many points.",
    )
    return IqrOutliers(q1, q3, lower, upper, outliers, int(values.size), share, interpretation)
