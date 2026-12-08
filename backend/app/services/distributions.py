"""Shape of a numeric metric: summaries, tail sensitivity, concentration, plot payloads and fences.

Missing values are dropped. Trimmed means cut the given percent from *each* tail (API.md);
top-tail sensitivity cuts only the largest values as a robustness check. Skewed positive data
default to Hubert & Vandervieren (2008) medcouple-adjusted boxplot fences via
`services.inference.adjusted_boxplot_fences`.
"""

import math
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Literal

import numpy as np
from scipy import stats

from app.schemas import (
    Concentration,
    DistributionSummary,
    Interpretation,
    LorenzPoint,
    Outlier,
    QqPoint,
    SensitivityPoint,
    TailSensitivityPoint,
)
from app.services import InsufficientDataError, finite_values, to_float_array
from app.services.inference import adjusted_boxplot_fences
from app.services.inference import concentration as compute_concentration
from app.services.interpret import Unit, assumption, build_interpretation, format_number

MIN_N = 3
MIN_SHAPE_N = 30  # below this, a calm skewness value says little about the shape
SKEWED = 1.0  # |skewness| above this: report the median next to the mean
ZERO_MEAN_SHIFT_SD = 0.05  # with a zero mean, a trimming shift above this many SDs is material
DEFAULT_TOP_TAIL_PCTS: tuple[float, ...] = (0.0, 0.1, 0.5, 1.0, 2.0, 5.0)
QQ_TAIL_POINTS_LOW = 3
QQ_TAIL_POINTS_HIGH = 10

FenceMethod = Literal["iqr", "medcouple", "log_iqr"]
QqKind = Literal["normal", "lognormal"]


@dataclass(frozen=True)
class Description:
    """`summary.kurtosis` is excess kurtosis; skew and kurtosis use the biased (moment) form."""

    summary: DistributionSummary
    sd: float
    q1: float
    q3: float
    n_missing: int
    interpretation: Interpretation
    tail_dominated: bool = False


@dataclass(frozen=True)
class TrimSensitivity:
    points: list[SensitivityPoint]
    max_change_pct: float | None
    interpretation: Interpretation


@dataclass(frozen=True)
class TailSensitivity:
    """Top-tail-only robustness check (largest values removed, not an alternative metric)."""

    points: list[TailSensitivityPoint]
    max_change_pct: float | None
    interpretation: Interpretation


@dataclass(frozen=True)
class ConcentrationPayload:
    """Top-tail share of a non-negative total and its Lorenz curve (0 to 100% in 5% steps)."""

    concentration: Concentration
    lorenz: list[LorenzPoint]
    top_0_1_pct_rows: int
    top_1_pct_rows: int
    gini: float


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
    """Normal or log-normal Q-Q points; `clipped_points` lists any points left outside the range."""

    theoretical: list[float]
    sample: list[float]
    correlation: float | None
    interpretation: Interpretation
    kind: QqKind = "normal"
    clipped_points: list[QqPoint] = field(default_factory=list)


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


@dataclass(frozen=True)
class FenceOutliers:
    """Outliers under the chosen fence method, with comparison counts across fence methods."""

    method: FenceMethod
    q1: float
    q3: float
    lower_fence: float
    upper_fence: float
    medcouple: float
    iqr_lower_fence: float
    iqr_upper_fence: float
    outliers: list[Outlier]
    n: int
    share_pct: float
    n_medcouple: int
    n_iqr: int
    n_log_iqr: int | None
    interpretation: Interpretation


def _sample_check(n: int):
    return assumption("At least 30 observations", n >= 30, f"n = {n}.")


def _skew(values: np.ndarray) -> float:
    return 0.0 if np.ptp(values) == 0 else float(stats.skew(values))


def _kurtosis(values: np.ndarray) -> float:
    return 0.0 if np.ptp(values) == 0 else float(stats.kurtosis(values))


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


def _mean_median_rule(unit: Unit | None) -> str:
    if unit == "usd":
        return "The mean is what adds up to revenue; the median is the typical order."
    return "The mean is what adds up to the total; the median is the typical observation."


def _check_tail_dominance(
    values: np.ndarray, skew: float, kurtosis: float
) -> tuple[bool, float, float]:
    """Detect when removing the extreme 0.5% cuts skewness or excess kurtosis by at least half."""
    n = values.size
    if n < MIN_SHAPE_N or np.ptp(values) == 0:
        return False, skew, kurtosis
    drop = max(1, math.ceil(0.005 * n - 1e-9))
    if n - drop < MIN_N:
        return False, skew, kurtosis
    ordered = np.sort(values)
    body = ordered[: n - drop] if skew >= 0 else ordered[drop:]
    body_skew = _skew(body)
    body_kurt = _kurtosis(body)
    dominated = (abs(skew) > 2.0 and abs(body_skew) < 0.5 * abs(skew)) or (
        kurtosis > 10.0 and body_kurt < 0.5 * kurtosis
    )
    return dominated, body_skew, body_kurt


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
        kurtosis=_kurtosis(values),
        n=int(values.size),
    )
    q1, q3 = (float(v) for v in np.percentile(values, [25, 75]))
    sd = float(values.std(ddof=1))
    skewed = abs(summary.skew) > SKEWED
    flag = not constant and bool(np.isin(values, (0.0, 1.0)).all())
    tail_dominated, body_skew, body_kurt = (
        (False, summary.skew, summary.kurtosis)
        if constant or flag
        else _check_tail_dominance(values, summary.skew, summary.kurtosis)
    )
    rule = _mean_median_rule(unit)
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
        action = (
            f"{rule} Separate distinct segments (such as wholesale) instead of trimming away "
            "legitimate orders."
            if unit == "usd"
            else f"{rule} Keep both visible and inspect the extreme tail as a separate segment."
        )
    elif values.size < MIN_SHAPE_N:
        headline = "Too few observations to judge the shape of the distribution"
        action = f"{rule} Show the individual values alongside both summaries."
    else:
        headline = "The mean is a fair summary of a typical value"
        action = f"{rule} Here both tell a similar story."
    n_missing = len(x) - values.size
    trimmed = (
        f", {trim_pct:g}% trimmed mean {format_number(summary.trimmed_mean, unit)}"
        if trim_pct > 0
        else ""
    )
    tail_note = (
        " Skewness and kurtosis are driven by a few extreme observations."
        if tail_dominated
        else ""
    )
    interpretation = build_interpretation(
        headline=headline,
        takeaway=(
            f"Mean {format_number(summary.mean, unit)}, "
            f"median {format_number(summary.median, unit)}{trimmed} over "
            f"{summary.n:,} observations.{tail_note}"
        ),
        action=action,
        test="Distribution diagnostics with medcouple fences and top-tail robustness check",
        statistics={
            "mean": summary.mean,
            "median": summary.median,
            "trimmed_mean": summary.trimmed_mean,
            "skew": summary.skew,
            "kurtosis": summary.kurtosis,
            "sd": sd,
            "n": summary.n,
            "tail_dominated": 1.0 if tail_dominated else 0.0,
            "skew_body": body_skew,
            "kurtosis_body": body_kurt,
        },
        assumptions=[
            assumption(
                "Roughly symmetric",
                not skewed and not constant,
                "No variation."
                if constant
                else f"Skewness {summary.skew:.3g}."
                + (" Driven by a few extreme observations." if tail_dominated else ""),
            ),
            _sample_check(summary.n),
        ],
        notes=(
            f"{rule} Trimmed means cut the stated percent from each tail; top-tail sensitivity "
            "removes only the largest values as a robustness check. Kurtosis is excess kurtosis."
        ),
        evidence_level="descriptive",
    )
    return Description(summary, sd, q1, q3, int(n_missing), interpretation, tail_dominated)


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
        evidence_level="descriptive",
    )
    return TrimSensitivity(points, change, interpretation)


def tail_sensitivity(
    x: Sequence[float],
    top_pcts: Sequence[float] = DEFAULT_TOP_TAIL_PCTS,
    *,
    unit: Unit | None = None,
) -> TailSensitivity:
    """Robustness check: remove only the largest `top_pct`% of observations (0% = full data).

    For `top_pct > 0`, removes `ceil(top_pct / 100 * n)` largest rows (capped at `n - 1` so at
    least one observation remains), matching API.md Wave 5 pin 8.
    """
    if len(top_pcts) == 0:
        raise ValueError("top_pcts must not be empty")
    for pct in top_pcts:
        if not 0 <= pct < 100:
            raise ValueError("top_pcts entries must lie in [0, 100)")
    values = np.sort(finite_values(x, "x", minimum=MIN_N))
    n = values.size
    points: list[TailSensitivityPoint] = []
    for pct in top_pcts:
        n_removed = 0 if pct == 0 else min(n - 1, max(1, math.ceil(pct / 100 * n - 1e-9)))
        remaining = values[: n - n_removed]
        points.append(
            TailSensitivityPoint(
                top_pct=float(pct),
                n_removed=int(n_removed),
                mean=float(remaining.mean()),
                median=float(np.median(remaining)),
            )
        )
    base = float(values.mean())
    sd = float(values.std(ddof=1))
    heaviest = max(points, key=lambda pt: pt.top_pct)
    zero_mean = abs(base) <= 1e-12 * float(np.abs(values).max())
    change = None if zero_mean else 100 * (heaviest.mean - base) / abs(base)
    sensitive = (
        abs(heaviest.mean - base) > ZERO_MEAN_SHIFT_SD * sd
        if change is None
        else abs(change) > 10
    )
    rule = _mean_median_rule(unit)
    if sensitive:
        headline = "Robustness check: a small upper tail moves the mean sharply"
        action = f"{rule} Use segment splits rather than dropping top values from headline revenue."
    else:
        headline = "Robustness check: the mean stays steady when the top tail is removed"
        action = f"{rule} Removing the largest values does not change the headline picture."
    interpretation = build_interpretation(
        headline=headline,
        takeaway=(
            f"Full mean {format_number(base, unit)}; removing the top {heaviest.top_pct:g}% "
            f"({heaviest.n_removed:,} largest) moves the mean to "
            f"{format_number(heaviest.mean, unit)}"
            + (
                f" ({0.0 if sd == 0 else abs(heaviest.mean - base) / sd:.2f} SD)."
                if change is None
                else f" ({change:+.1f}%)."
            )
        ),
        action=action,
        test="Top-tail robustness check",
        statistics={"mean": base, "top_trimmed_mean": heaviest.mean, "change_pct": change},
        assumptions=[_sample_check(n)],
        notes=(
            "Robustness check only, not an alternative revenue metric. "
            "Removes ceil(top_pct / 100 x n) largest rows without touching small orders."
        ),
        evidence_level="descriptive",
    )
    return TailSensitivity(points, change, interpretation)


def concentration_payload(
    x: Sequence[float], *, lorenz_steps: int = 21
) -> ConcentrationPayload | None:
    """Top-tail concentration (0.1% and 1%) and Lorenz curve (0 to 100% in 5% steps).

    Returns None when values contain negatives or sum to zero (concentration is undefined).
    Delegates all math to `services.inference.concentration`.
    """
    values = finite_values(x, "x", minimum=1)
    if (values < 0).any() or float(values.sum()) <= 0:
        return None
    result = compute_concentration(values, top_pct=(0.1, 1.0), max_points=lorenz_steps)
    top_01, top_1 = result.top[0], result.top[1]
    lorenz = [
        LorenzPoint(population_pct=round(100.0 * pop, 6), value_pct=round(100.0 * val, 6))
        for pop, val in zip(result.lorenz_population, result.lorenz_value, strict=True)
    ]
    return ConcentrationPayload(
        concentration=Concentration(
            top_0_1_pct_share=float(top_01.share_pct),
            top_1_pct_share=float(top_1.share_pct),
        ),
        lorenz=lorenz,
        top_0_1_pct_rows=top_01.n_rows,
        top_1_pct_rows=top_1.n_rows,
        gini=result.gini,
    )


def _plot_interpretation(headline: str, takeaway: str, test: str, statistics: dict, n: int):
    return build_interpretation(
        headline=headline,
        takeaway=takeaway,
        action="Read this chart together with the mean, median and top-tail robustness check.",
        test=test,
        statistics=statistics,
        assumptions=[_sample_check(n)],
        evidence_level="descriptive",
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


def qq_payload(x: Sequence[float], points: int = 99, *, kind: QqKind = "normal") -> QqPayload:
    """Normal or log-normal Q-Q plot using exact Hazen positions (i + 0.5) / n.

    Never clips tail observations silently:
    - `kind="lognormal"` transforms positive values via `ln(x)` and draws the full range including
      extreme upper/lower order statistics (`clipped_points` is empty).
    - `kind="normal"` separates extreme points outside `[p01 - 3*(p99 - p01), p99 + 3*(p99 - p01)]`
      into `clipped_points` so the linear scale stays readable while every clipped point is
      annotated explicitly.
    """
    if points < 2:
        raise ValueError("points must be at least 2")
    if kind not in ("normal", "lognormal"):
        raise ValueError("kind must be 'normal' or 'lognormal'")
    values = finite_values(x, "x", minimum=MIN_N)
    if kind == "lognormal" and (values <= 0).any():
        raise ValueError("log-normal Q-Q requires strictly positive values")
    transformed = np.log(values) if kind == "lognormal" else values
    ordered = np.sort(transformed)
    n = ordered.size
    probabilities = (np.arange(n, dtype=float) + 0.5) / n
    z_all = stats.norm.ppf(probabilities)

    clipped_mask = np.zeros(n, dtype=bool)
    if kind == "normal" and n >= MIN_SHAPE_N:
        p01, p99 = (float(v) for v in np.quantile(ordered, [0.01, 0.99]))
        span = p99 - p01
        if span > 0:
            lower_cap = p01 - 3.0 * span
            upper_cap = p99 + 3.0 * span
            clipped_mask = (ordered < lower_cap) | (ordered > upper_cap)

    clipped_indices = np.flatnonzero(clipped_mask)
    clipped_points = [
        QqPoint(theoretical=float(z_all[i]), sample=float(ordered[i])) for i in clipped_indices
    ]
    drawn_idx = np.flatnonzero(~clipped_mask)
    if drawn_idx.size == 0:
        drawn_idx = np.arange(n)
        clipped_points = []

    if drawn_idx.size <= points:
        chosen = drawn_idx
    else:
        grid_pos = np.round(np.linspace(0, drawn_idx.size - 1, points)).astype(int)
        low_tail = np.arange(min(QQ_TAIL_POINTS_LOW, drawn_idx.size))
        high_tail = np.arange(max(0, drawn_idx.size - QQ_TAIL_POINTS_HIGH), drawn_idx.size)
        chosen = drawn_idx[np.unique(np.concatenate([grid_pos, low_tail, high_tail]))]

    theoretical = z_all[chosen]
    sample = ordered[chosen]
    correlation = None if np.ptp(ordered) == 0 else float(np.corrcoef(z_all, ordered)[0, 1])
    skew_t = _skew(ordered)
    kurt_t = _kurtosis(ordered)
    close_fit = (
        correlation is not None
        and correlation > 0.98
        and abs(skew_t) < 0.5
        and abs(kurt_t) < 1.0
    )
    dist_name = "log-normal" if kind == "lognormal" else "normal"
    if correlation is None:
        headline = f"No spread to compare with a {dist_name} distribution"
    elif n < MIN_SHAPE_N:
        headline = f"Too few observations to judge {dist_name} fit"
    elif close_fit:
        headline = f"No strong departure from a {dist_name} distribution"
    else:
        headline = f"The data depart from a {dist_name} distribution"
    clip_note = (
        f" {len(clipped_points):,} extreme point(s) lie outside the linear range and are "
        "annotated separately."
        if clipped_points
        else ""
    )
    interpretation = _plot_interpretation(
        headline,
        f"Bends away from a straight line show skew or heavy tails.{clip_note}",
        "Log-normal quantile-quantile plot"
        if kind == "lognormal"
        else "Normal quantile-quantile plot",
        {"correlation": correlation, "n": n, "n_clipped": len(clipped_points)},
        int(n),
    )
    return QqPayload(
        theoretical.tolist(),
        sample.tolist(),
        correlation,
        interpretation,
        kind=kind,
        clipped_points=clipped_points,
    )


def _flag_mask(
    raw: np.ndarray,
    keep: np.ndarray,
    lower: float,
    upper: float,
    side: Literal["upper", "lower", "both"],
) -> np.ndarray:
    flagged = np.zeros(raw.size, dtype=bool)
    if side in ("upper", "both"):
        flagged |= keep & (raw > upper)
    if side in ("lower", "both"):
        flagged |= keep & (raw < lower)
    return flagged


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
    flagged = _flag_mask(raw, keep, lower, upper, side)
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
        evidence_level="descriptive",
    )
    return IqrOutliers(q1, q3, lower, upper, outliers, int(values.size), share, interpretation)


def fence_outliers(
    x: Sequence[float],
    ids: Sequence[int | str] | None = None,
    *,
    method: FenceMethod | Literal["auto"] = "auto",
    k: float = 1.5,
    side: Literal["upper", "lower", "both"] = "upper",
    unit: Unit | None = None,
) -> FenceOutliers:
    """Flag extreme values using medcouple-adjusted fences (default for skewed positive data),
    classic Tukey 1.5xIQR fences, or log-IQR fences, reporting counts under each method.

    Medcouple fences come from `services.inference.adjusted_boxplot_fences` (Hubert & Vandervieren
    2008). `ids` aligns with `x` including missing entries.
    """
    if side not in ("upper", "lower", "both") or k <= 0:
        raise ValueError("side must be upper, lower or both, and k positive")
    if method not in ("auto", "iqr", "medcouple", "log_iqr"):
        raise ValueError("method must be 'auto', 'iqr', 'medcouple' or 'log_iqr'")
    raw = to_float_array(x, "x")
    labels = list(range(raw.size)) if ids is None else list(ids)
    if len(labels) != raw.size:
        raise ValueError("ids must align with x")
    keep = ~np.isnan(raw)
    values = raw[keep]
    if values.size < MIN_N:
        raise InsufficientDataError(f"outlier detection needs at least {MIN_N} values")

    adjusted = adjusted_boxplot_fences(values, k=k)
    positive = bool((values > 0).all())
    if method == "log_iqr" and not positive:
        raise ValueError("log_iqr fences require strictly positive values")

    chosen: FenceMethod
    if method == "auto":
        chosen = (
            "medcouple"
            if positive and abs(_skew(values)) > SKEWED and adjusted.iqr > 0
            else "iqr"
        )
    else:
        chosen = method

    log_low = log_high = None
    n_log_iqr: int | None = None
    if positive:
        log_vals = np.log(values)
        lq1, lq3 = (float(v) for v in np.quantile(log_vals, [0.25, 0.75]))
        liqr = lq3 - lq1
        log_low, log_high = math.exp(lq1 - k * liqr), math.exp(lq3 + k * liqr)
        n_log_iqr = int(_flag_mask(raw, keep, log_low, log_high, side).sum())

    mc_mask = _flag_mask(raw, keep, adjusted.lower, adjusted.upper, side)
    iqr_mask = _flag_mask(raw, keep, adjusted.classic_lower, adjusted.classic_upper, side)
    n_medcouple = int(mc_mask.sum())
    n_iqr = int(iqr_mask.sum())

    if chosen == "medcouple":
        lower, upper, flagged = adjusted.lower, adjusted.upper, mc_mask
        test_name = f"Medcouple-adjusted boxplot fences (MC = {adjusted.medcouple:.3f}, {side})"
    elif chosen == "log_iqr":
        assert log_low is not None and log_high is not None
        lower, upper = log_low, log_high
        flagged = _flag_mask(raw, keep, lower, upper, side)
        test_name = f"Log-scale Tukey fences ({k:g} x IQR on ln(x), {side})"
    else:
        lower, upper, flagged = adjusted.classic_lower, adjusted.classic_upper, iqr_mask
        test_name = f"Tukey fences ({k:g} x IQR, {side})"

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
    comparison = (
        f"Medcouple-adjusted fences flag {n_medcouple:,} vs. {n_iqr:,} with classic 1.5xIQR"
        + (f" ({n_log_iqr:,} on log-IQR)." if n_log_iqr is not None else ".")
    )
    interpretation = build_interpretation(
        headline=(
            f"{len(outliers):,} observations lie beyond the {chosen} fence"
            if outliers
            else f"No observations lie beyond the {chosen} fence"
        ),
        takeaway=f"{share:.1f}% of {values.size:,} observations flagged. {comparison}",
        action=(
            "Check whether flagged rows belong to a separate segment (such as wholesale) "
            "before treating them as errors."
            if outliers
            else "No follow-up is needed for this check."
        ),
        test=test_name,
        statistics={
            "lower_fence": lower,
            "upper_fence": upper,
            "iqr_fence": adjusted.classic_upper,
            "medcouple": adjusted.medcouple,
            "n_outliers": len(outliers),
            "n_medcouple_outliers": n_medcouple,
            "n_iqr_outliers": n_iqr,
            "n_log_iqr_outliers": n_log_iqr,
            "outlier_share_pct": share,
        },
        assumptions=[
            assumption(
                "Non-zero interquartile range",
                adjusted.iqr > 0,
                f"IQR = {format_number(adjusted.iqr, unit)}.",
            )
        ],
        notes=(
            f"{comparison} A fence flag is a prompt to inspect segments, not proof of an error."
        ),
        evidence_level="descriptive",
    )
    return FenceOutliers(
        method=chosen,
        q1=adjusted.q1,
        q3=adjusted.q3,
        lower_fence=lower,
        upper_fence=upper,
        medcouple=adjusted.medcouple,
        iqr_lower_fence=adjusted.classic_lower,
        iqr_upper_fence=adjusted.classic_upper,
        outliers=outliers,
        n=int(values.size),
        share_pct=share,
        n_medcouple=n_medcouple,
        n_iqr=n_iqr,
        n_log_iqr=n_log_iqr,
        interpretation=interpretation,
    )
