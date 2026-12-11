"""STL decomposition, CUSUM changepoints and exponential smoothing forecasts.

Series are pandas Series indexed by date, at a fixed spacing (daily, weekly, ...). A missing date
is treated as a missing observation, so callers must fill in true zeros (e.g. days without orders).
"""

import datetime as dt
import math
import warnings
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Literal

import numpy as np
import pandas as pd
from scipy import stats
from statsmodels.regression.linear_model import OLS
from statsmodels.stats.diagnostic import acorr_ljungbox
from statsmodels.tsa.exponential_smoothing.ets import ETSModel
from statsmodels.tsa.seasonal import STL

from app.schemas import (
    Backtest,
    Changepoint,
    CusumP,
    ForecastPoint,
    Interpretation,
    LevelShift,
    StlPoint,
    VarianceChange,
)
from app.services import SEED, InsufficientDataError, to_float_array
from app.services.inference import MIN_BLOCKS, block_bootstrap_test, block_length_ar1
from app.services.interpret import (
    Unit,
    assumption,
    build_interpretation,
    format_change,
    format_number,
    format_p,
)

MAX_MISSING_SHARE = 0.2
MIN_FORECAST_N = 10
RELIABLE_FORECAST_N = 30
MAX_BACKTEST_WINDOWS = 6
SEASONAL_ALPHA = 0.01
VARIANCE_ALPHA = 0.01
VARIANCE_RESAMPLES = 999
MAX_AUTOCORRELATION = 0.5
EDGE_ALPHA = 0.05  # a break too close to an end is only ever reported as "possible"
TRIM_ALPHA = 0.2  # a pinned peak this unusual is cut off, so it cannot hide interior shifts
DATING_MARGIN = 3  # fewest periods a re-dated shift leaves between itself and an end or shift
DATING_REACH = 2  # farthest a shift is re-dated from its CUSUM split, in minimum segments
DATING_ROUNDS = 10  # most passes of re-dating over the changepoints; they settle well before
STEP_PENALTY = 1.5  # of log(n), that a level step alone must beat a straight line by
NESTED_PENALTY = 3.5  # of log(n), that adding a step to a straight line must improve the fit by
QUADRATIC_PENALTY = 3.0  # of log(n), that line plus step must beat a quadratic by
# Per frequency: STL period, forecast season (1 = none), CUSUM block and minimum segment.
FREQUENCIES = {"D": (7, 7, 7, 14), "W": (4, 1, 4, 6)}

_SHIFT_ACTIONS: dict[str, str] = {
    "checkout_latency_ms": (
        "Inspect checkout deployments, third-party scripts, backend API changes, or "
        "infrastructure rollouts around {date}. Check whether the shift is isolated to one "
        "device or region before rolling back."
    ),
    "sessions": (
        "Check acquisition campaigns, channel mix shifts, tracking tags, or site availability "
        "changes around {date}."
    ),
    "orders": (
        "Check traffic volume, checkout funnel health, inventory availability, and active "
        "promotions around {date}."
    ),
    "conversion_pct": (
        "Audit channel mix, checkout funnel performance (including latency), landing pages, "
        "and promo activity around {date}."
    ),
    "revenue": (
        "Decompose the change around {date} across traffic, conversion, order value, and "
        "discounting, and check for wholesale or promotional mix shifts."
    ),
    "net_margin": (
        "Decompose the profit shift around {date} across volume, discounting, product mix, "
        "and wholesale orders."
    ),
    "aov": (
        "Check basket composition, wholesale orders, pricing or discounting changes, and "
        "product mix around {date}."
    ),
}

_QUIET_ACTIONS: dict[str, str] = {
    "checkout_latency_ms": (
        "Continue monitoring checkout latency across mean and tail percentiles (p75/p95); "
        "inspect device splits if slowdowns are suspected."
    ),
    "sessions": "Keep monitoring daily traffic volume and channel mix for sustained shifts.",
    "orders": "Keep monitoring order volume alongside sessions and conversion rate.",
    "conversion_pct": (
        "Keep monitoring conversion alongside channel mix so composition shifts do not mask "
        "rate changes."
    ),
    "revenue": "Keep monitoring revenue alongside volume, conversion, and order-value drivers.",
    "net_margin": "Keep monitoring net profit alongside volume, discounting, and cost drivers.",
    "aov": (
        "Monitor median order value alongside mean AOV so a few large orders do not mask "
        "typical basket trends."
    ),
}


def _shift_action(metric: str | None, date_iso: str) -> str:
    template = _SHIFT_ACTIONS.get(
        metric or "",
        "Review operational, product, or measurement changes made around {date}.",
    )
    return template.format(date=date_iso)


def _quiet_action(metric: str | None) -> str:
    return _QUIET_ACTIONS.get(
        metric or "",
        "Keep monitoring, and inspect the chart if you expect a change.",
    )


def _format_cusum_p(cusum_p: CusumP | None, fallback: float) -> str:
    """Format a block-bootstrap p-value honestly, printing the floor when no resample exceeded."""
    if cusum_p is not None and cusum_p.floor_hit:
        floor = 1.0 / (cusum_p.resamples + 1)
        return f"p < {floor:g}, {cusum_p.resamples} resamples"
    if cusum_p is not None:
        return f"{format_p(cusum_p.value)}, {cusum_p.resamples} resamples"
    return format_p(fallback)


@dataclass(frozen=True)
class StlResult:
    points: list[StlPoint]
    period: int
    seasonal_window: int
    robust: bool
    n_filled: int
    seasonal_strength: float
    trend_strength: float
    interpretation: Interpretation

    def _column(self, name: str) -> pd.Series:
        index = pd.DatetimeIndex([p.date for p in self.points])
        return pd.Series([getattr(p, name) for p in self.points], index=index, name=name)

    @property
    def observed(self) -> pd.Series:
        return self._column("observed")

    @property
    def trend(self) -> pd.Series:
        return self._column("trend")

    @property
    def seasonal(self) -> pd.Series:
        return self._column("seasonal")

    @property
    def resid(self) -> pd.Series:
        return self._column("resid")

    @property
    def deseasonalized(self) -> pd.Series:
        """Observed minus seasonal (= trend + residual): the series that carries level shifts."""
        return (self.observed - self.seasonal).rename("deseasonalized")


@dataclass(frozen=True)
class CusumResult:
    """`changepoints` holds the accepted level shifts, oldest first.

    `peak_date`/`p_value` describe the CUSUM peak of the whole series whether or not it was
    accepted; `cusum` is the cumulative sum of deviations from the mean. `cusum_p` carries the
    moving-block bootstrap p-value, resample count, floor indicator and block length; `few_blocks`
    flags short, persistent series where fewer than `MIN_BLOCKS` blocks fit and the bootstrap p is
    optimistic. `on_trend` holds the dates of shifts that sit on a trend: their `magnitude` is the
    step net of the slope, not a difference of means, and the p-value covers the drift too.
    """

    changepoints: list[Changepoint]
    peak_date: pd.Timestamp
    p_value: float
    cusum: list[float]
    noise_sd: float
    interpretation: Interpretation
    cusum_p: CusumP | None = None
    few_blocks: bool = False
    on_trend: frozenset[dt.date] = frozenset()


@dataclass(frozen=True)
class TimeseriesAnalysis:
    """Everything behind POST /api/statlab/timeseries, under one interpretation.

    `changepoints` or `forecast` is empty when the series is too short for that step; a failed
    assumption says so.
    """

    stl: list[StlPoint]
    changepoints: list[Changepoint]
    forecast: list[ForecastPoint]
    interpretation: Interpretation
    level_shift: LevelShift | None = None
    cusum_p: CusumP | None = None
    variance_change: VarianceChange | None = None
    backtest: Backtest | None = None
    forecast_fit_from: dt.date | None = None
    forecast_caveats: list[str] = field(default_factory=list)
    few_blocks: bool = False


@dataclass(frozen=True)
class ForecastResult:
    points: list[ForecastPoint]
    model: str
    aicc: float | None
    resid_sd: float
    n_filled: int
    interpretation: Interpretation


def _dated(series: pd.Series) -> pd.Series:
    """Float series on a sorted DatetimeIndex."""
    if not isinstance(series, pd.Series):
        raise ValueError("a pandas Series indexed by date is required")
    if series.index.dtype.kind in "iufb":
        raise ValueError("the series index must hold dates")
    index = pd.DatetimeIndex(pd.to_datetime(series.index))
    if index.hasnans or index.has_duplicates:
        raise ValueError("dates must be complete and unique")
    return pd.Series(to_float_array(series.to_numpy(), "series"), index=index).sort_index()


def _regular(series: pd.Series) -> tuple[pd.Series, pd.Timedelta, int]:
    """Place the series on an evenly spaced grid and fill gaps by linear interpolation."""
    data = _dated(series)
    if len(data) < 2:
        raise InsufficientDataError("a time series needs at least two dates")
    gaps = data.index[1:] - data.index[:-1]
    step = gaps.min()
    if any(gap % step != pd.Timedelta(0) for gap in gaps):
        raise ValueError("dates are not evenly spaced")
    grid = pd.date_range(data.index[0], data.index[-1], freq=step)
    full = data.reindex(grid)
    n_filled = int(full.isna().sum())
    if n_filled > MAX_MISSING_SHARE * len(full):
        raise InsufficientDataError(f"{n_filled} of {len(full)} periods are missing")
    return full.interpolate(limit_direction="both"), step, n_filled


def _strength(component: np.ndarray, resid: np.ndarray) -> float:
    """max(0, 1 - Var(resid) / Var(component + resid)) (Wang, Smith and Hyndman, 2006)."""
    total = np.var(component + resid)
    return 0.0 if total <= 1e-20 else float(max(0.0, 1 - np.var(resid) / total))


def _seasonality_p(values: np.ndarray, period: int) -> float | None:
    """Kruskal-Wallis test of the position-in-cycle effect after a centred moving average.

    STL's own seasonal component absorbs noise, so its strength alone cannot show that a pattern
    exists. None with fewer than four cycles.
    """
    if values.size < 4 * period:
        return None
    weights = np.ones(period) if period % 2 else np.r_[0.5, np.ones(period - 1), 0.5]
    offset = weights.size // 2
    average = np.convolve(values, weights / period, mode="valid")
    detrended = values[offset : offset + average.size] - average
    if np.ptp(detrended) <= 1e-9 * max(float(np.abs(values).max()), 1.0):
        return 1.0
    phase = (np.arange(average.size) + offset) % period
    return float(stats.kruskal(*(detrended[phase == i] for i in range(period))).pvalue)


def stl_decompose(
    series: pd.Series,
    period: int = 7,
    *,
    seasonal: int = 7,
    robust: bool = False,
    unit: Unit | None = None,
) -> StlResult:
    """Seasonal-trend decomposition by LOESS (Cleveland et al., 1990), additive.

    Non-robust by default (DATA_SPEC T6): robust weights let the trend bend around a level step,
    which hides it from changepoint detection.
    """
    if period < 2:
        raise ValueError("period must be at least 2")
    data, _, n_filled = _regular(series)
    if len(data) < 2 * period:
        raise InsufficientDataError(f"STL needs two full cycles: {2 * period} periods")
    values = data.to_numpy()
    fitted = STL(values, period=period, seasonal=seasonal, robust=robust).fit()
    trend, season = np.asarray(fitted.trend), np.asarray(fitted.seasonal)
    resid = values - trend - season
    points = [
        StlPoint(
            date=day.date(),
            observed=float(values[i]),
            trend=float(trend[i]),
            seasonal=float(season[i]),
            resid=float(resid[i]),
        )
        for i, day in enumerate(data.index)
    ]
    seasonal_strength = _strength(season, resid)
    trend_strength = _strength(trend, resid)
    spread = 1.4826 * float(np.median(np.abs(resid - np.median(resid))))
    n_unusual = int((np.abs(resid) > 4 * spread).sum()) if spread > 0 else 0
    seasonal_p = _seasonality_p(values, period)
    if seasonal_p is None:
        headline = f"Too few cycles to confirm a repeating {period}-period pattern"
    elif seasonal_p >= SEASONAL_ALPHA:
        headline = f"No clear repeating {period}-period pattern"
    else:
        strong, moderate = seasonal_strength > 0.6, seasonal_strength > 0.3
        size = "strong" if strong else "moderate" if moderate else "weak"
        headline = f"The series has a {size} repeating {period}-period pattern"
    interpretation = build_interpretation(
        headline=headline,
        takeaway=(
            f"The underlying trend runs from {format_number(trend[0], unit)} to "
            f"{format_number(trend[-1], unit)}. {n_unusual} periods deviate unusually "
            "from trend plus seasonal pattern."
        ),
        action="Compare periods on the trend or seasonally adjusted values, not single readings.",
        test=f"STL (period {period}, seasonal window {seasonal}, "
        f"{'robust' if robust else 'non-robust'})",
        statistics={
            "seasonal_strength": seasonal_strength,
            "seasonal_p_value": seasonal_p,
            "trend_strength": trend_strength,
            "resid_sd": float(np.std(resid, ddof=1)),
            "n": len(points),
        },
        assumptions=[
            assumption(
                "At least four full cycles",
                len(points) >= 4 * period,
                f"{len(points) / period:.1f} cycles observed.",
            ),
            assumption(
                "Complete series",
                n_filled == 0,
                "No gaps." if n_filled == 0 else f"{n_filled} gaps filled by interpolation.",
            ),
        ],
        notes="Additive decomposition: observed = trend + seasonal + residual.",
    )
    return StlResult(
        points,
        period,
        seasonal,
        robust,
        n_filled,
        seasonal_strength,
        trend_strength,
        interpretation,
    )


# --- Changepoints ---------------------------------------------------------------------------


def _robust_block_length_ar1(values: np.ndarray) -> int:
    """Politis-White AR(1) block length from jump-trimmed first differences.

    For x_t = mu_t + u_t with piecewise-constant (or linearly trending) mean mu_t and stationary
    AR(1) noise u_t = rho u_{t-1} + e_t, first differences d_t = x_t - x_{t-1} satisfy
    Corr(d_t, d_{t-1}) = -(1 - rho) / 2, so rho = 1 + 2 * Corr(d_t, d_{t-1}) (Hall & Van Keilegom
    2003). Dropping jump spikes |d_t - median(d)| > 4 * MAD prevents level shifts from inflating
    rho while keeping exact Politis-White (2004) / Patton-Politis-White (2009) block lengths under
    stationary AR(1) nulls.
    """
    n = values.size
    if n < 8:
        return 1
    diffs = np.diff(values)
    med = float(np.median(diffs))
    mad = 1.4826 * float(np.median(np.abs(diffs - med)))
    keep = np.abs(diffs - med) <= 4.0 * mad if mad > 0 else np.ones(diffs.size, dtype=bool)
    pair = keep[1:] & keep[:-1]
    if int(pair.sum()) < 4:
        return block_length_ar1(values)
    centred = diffs - float(diffs[keep].mean())
    var_d = float(np.sum(centred[keep] ** 2)) / int(keep.sum())
    if var_d <= 0:
        return 1
    cov_d = float(centred[1:][pair] @ centred[:-1][pair]) / int(pair.sum())
    rho = min(max(1.0 + 2.0 * (cov_d / var_d), 0.0), 0.95)
    b = (6.0 * rho**2 / (1.0 - rho**2) ** 2) ** (1.0 / 3.0) * n ** (1.0 / 3.0)
    return int(min(max(1, math.ceil(b)), n // 3))


def _cusum(values: np.ndarray) -> np.ndarray:
    return np.cumsum(values - values.mean())


def _test_split(
    values: np.ndarray, margin: int, block: int, n_perm: int, rng: np.random.Generator
) -> tuple[int, int, bool, float]:
    """CUSUM split of one segment, its unrestricted peak, whether it is pinned, and a p-value.

    The split is the index (first point of the new level) maximizing |S_k|, at least `margin`
    from both ends. It is "pinned" when the unrestricted peak lies inside a margin, so the split
    would misdate the break; the test then uses the unrestricted statistic. Under no change,
    blocks of consecutive values are exchangeable, which keeps short-range autocorrelation;
    p = (1 + #{permuted max >= observed}) / (1 + n_perm).
    """
    full = np.abs(_cusum(values))[:-1]
    window = slice(margin - 1, values.size - margin)
    split = margin + int(np.argmax(full[window]))
    peak = 1 + int(np.argmax(full))
    pinned = peak < margin or peak > values.size - margin
    if pinned:
        window = slice(0, values.size - 1)
    observed = full[window].max()
    exceed = 0
    for _ in range(n_perm):
        rotated = np.roll(values, rng.integers(values.size))
        blocks = np.array_split(rotated, np.arange(block, values.size, block))
        shuffled = np.concatenate([blocks[i] for i in rng.permutation(len(blocks))])
        exceed += np.abs(_cusum(shuffled))[:-1][window].max() >= observed * (1 - 1e-12)
    return split, peak, pinned, (1 + exceed) / (1 + n_perm)


def _step_beats_line(values: np.ndarray, split: int) -> bool:
    """A two-level step must beat a straight-line trend by a penalized margin.

    n log(SSE_line / SSE_step) > 1.5 log(n). BIC would charge the step's one extra coefficient
    log(n); the date was also chosen to fit, so it is charged more (1.5 was calibrated by
    simulation). With no margin a steady trend with no break raised a false alarm on 14.6% of
    series; with it, 4.2%.
    """
    before, after = values[:split], values[split:]
    step = np.sum((before - before.mean()) ** 2) + np.sum((after - after.mean()) ** 2)
    x = np.arange(values.size)
    line = np.sum((values - np.polyval(np.polyfit(x, values, 1), x)) ** 2)
    n = values.size
    return bool(step * n ** (STEP_PENALTY / n) < line)


@dataclass(frozen=True)
class _TrendStep:
    """The best fit of one straight line plus one step to a segment."""

    split: int  # first index of the new level
    size: float  # fitted height of the step, net of the slope
    beats_line: bool  # the step improves on the line alone (nested) and on a quadratic


def _trend_step(values: np.ndarray, margin: int) -> _TrendStep:
    """Nested test of y = a + b t + d 1[t >= k] against y = a + b t (sup-F over k).

    This finds a step riding on a trend, which a step alone cannot beat the line on. k is chosen
    to fit, so the improvement n log(SSE_line / SSE_both) must exceed 3.5 log(n) (calibrated by
    simulation) rather than BIC's log(n), after dividing out the variance inflation
    (1 + rho) / (1 - rho) of the residuals' positive lag-1 autocorrelation rho. A curved trend is
    also better fitted by a line plus a step than by a line, so the pair must beat a quadratic
    too, by 3 log(n).
    """
    n = values.size
    t = np.arange(n, dtype=float)
    basis, _ = np.linalg.qr(np.column_stack([np.ones(n), t]))
    off_line = values - basis @ (basis.T @ values)
    sizes = np.arange(margin, n - margin + 1)
    # Tail sums give every candidate step's projections off the line without building the steps.
    cross = np.cumsum(off_line[::-1])[::-1][sizes]
    shared = np.cumsum(basis[::-1], axis=0)[::-1][sizes]
    spread = (n - sizes) - np.sum(shared**2, axis=1)
    best = int(np.argmax(cross**2 / spread))
    split, size = int(sizes[best]), float(cross[best] / spread[best])
    step = (t >= split).astype(float)
    resid = off_line - size * (step - basis @ (basis.T @ step))
    floor = 1e-24 * max(float(values @ values), 1.0)
    both = max(float(resid @ resid), floor)
    rho = min(max(float(resid[1:] @ resid[:-1]) / both, 0.0), 0.9)
    deflate = (1 - rho) / (1 + rho)

    def gain(error: float) -> float:
        return n * math.log(max(error, floor) / both) * deflate

    quadratic = values - np.polyval(np.polyfit(t, values, 2), t)
    beats_line = gain(float(off_line @ off_line)) > NESTED_PENALTY * math.log(n) and gain(
        float(quadratic @ quadratic)
    ) > QUADRATIC_PENALTY * math.log(n)
    return _TrendStep(split, size, bool(beats_line))


def _steps_on_a_common_slope(values: np.ndarray, splits: list[int]) -> np.ndarray:
    """Least-squares step heights at `splits`, fitted together with one straight line."""
    t = np.arange(values.size)
    design = np.column_stack([np.ones(values.size), t, *(t >= at for at in splits)])
    return np.linalg.lstsq(design.astype(float), values, rcond=None)[0][2:]


def _redate(
    values: np.ndarray,
    splits: list[int],
    low: int,
    high: int,
    margin: int,
    reach: int,
    held: frozenset[int] = frozenset(),
) -> list[int]:
    """Least-squares dates for accepted changepoints within values[low:high].

    One changepoint at a time, with the others held fixed, moves to the split k of the segment
    between its neighbours that leaves the least squared error around two means, at least
    `margin` periods from both neighbours and at most `reach` periods from its detected split.
    With S_k the CUSUM of that segment of n values, the error is SST - S_k^2 n / (k (n - k)) and
    the step is -S_k n / (k (n - k)); only splits that step in the direction of the detected
    shift count. Rounds repeat until nothing moves. Splits in `held` were dated with the trend in
    the model and stay where they are: two means would pull them back towards the middle.
    """
    dates = list(splits)
    bounds = [low, *dates, high]
    directions = [
        np.sign(values[at : bounds[i + 2]].mean() - values[bounds[i] : at].mean())
        for i, at in enumerate(dates)
    ]
    for _ in range(DATING_ROUNDS):
        previous = list(dates)
        for i, at in enumerate(dates):
            if splits[i] in held:
                continue
            start = dates[i - 1] if i else low
            stop = dates[i + 1] if i + 1 < len(dates) else high
            segment = values[start:stop]
            sizes = np.arange(margin, segment.size - margin + 1)
            sizes = sizes[np.abs(start + sizes - splits[i]) <= reach]
            path = _cusum(segment)[sizes - 1]
            gain = path**2 * segment.size / (sizes * (segment.size - sizes))
            gain[np.sign(-path) != directions[i]] = -np.inf
            if gain.size and np.isfinite(gain.max()):
                best = start + int(sizes[np.argmax(gain)])
                current = np.flatnonzero(start + sizes == at)
                if not current.size or gain.max() > gain[current[0]] * (1 + 1e-12):
                    dates[i] = best
        if dates == previous:
            break
    return dates


def cusum_changepoints(
    resid: pd.Series,
    *,
    level: pd.Series | None = None,
    alpha: float = 0.01,
    n_perm: int = 999,
    block_length: int = 7,
    min_segment: int = 14,
    min_shift_sd: float = 1.0,
    max_changepoints: int = 3,
    seed: int = SEED,
    unit: Unit | None = None,
    metric: str | None = None,
) -> CusumResult:
    """Detect level shifts with the CUSUM statistic S_k = sum_{i<=k} (x_i - mean(x)).

    x is `level` when given, else `resid`. From an STL fit, pass `level=stl.deseasonalized` to get
    shift sizes in metric units: residuals alone still point at a step, but the trend has absorbed
    its size. Segments are split recursively (binary segmentation) and each accepted shift is
    re-dated by least squares between its neighbours (`_redate`). The reported p-value (`cusum_p`,
    and `changepoints[0].p_value` when a shift is accepted) comes from
    `inference.block_bootstrap_test` (moving-block bootstrap, Kunsch 1989) with Politis-White
    AR(1) block length estimated via jump-trimmed first differences so a real step does not
    inflate lag-1 autocorrelation while genuine persistence raises the block length.
    Candidate shifts whose moving-block bootstrap p exceeds `alpha` are rejected. When fewer than
    `MIN_BLOCKS` (8) blocks fit (`few_blocks`), the p-value is optimistic (13-16% false-alarm rate
    instead of 5% on short persistent series) and the prose treats any shift as tentative rather
    than clear.
    """
    if not 0 < alpha < 1:
        raise ValueError("alpha must be strictly between 0 and 1")
    if min_segment < 2 or block_length < 1 or n_perm < 1 or max_changepoints < 1:
        raise ValueError("invalid changepoint settings")
    data = _dated(resid)
    if level is not None:
        shifted = _dated(level)
        if not shifted.index.equals(data.index):
            raise ValueError("level and resid must share the same dates")
        data = shifted
    data = data.dropna()
    if len(data) < 2 * min_segment:
        raise InsufficientDataError(f"changepoint detection needs {2 * min_segment} periods")
    if block_length >= len(data):
        raise ValueError("block_length must be shorter than the series, or nothing is permuted")
    values = data.to_numpy()
    differences = np.diff(values)
    noise_sd = float(
        1.4826 * np.median(np.abs(differences - np.median(differences))) / math.sqrt(2)
    )
    flat = bool(np.ptp(values) == 0)
    rng = np.random.default_rng(seed)

    path = _cusum(values)
    peak = 1 if flat else int(np.argmax(np.abs(path[:-1]))) + 1
    overall_p = 1.0
    rejected_because = "evidence"
    low, high = 0, values.size  # the stretch left after cutting off edge breaks
    edge_break: int | None = None
    found: dict[int, float] = {}
    on_trend: set[int] = set()  # splits dated by line plus step, not by two means
    queue = [(0, values.size)]
    while queue and not flat:
        start, stop = queue.pop(0)
        segment = values[start:stop]
        if segment.size < 2 * min_segment or segment.size <= block_length or np.ptp(segment) == 0:
            continue
        if len(found) >= max_changepoints:
            # Only cutting a break off an end can still change the result: skip other segments.
            free = 1 + int(np.argmax(np.abs(_cusum(segment))[:-1]))
            ends_low = start == low and free < min_segment
            ends_high = stop == high and free > segment.size - min_segment
            if not (ends_low or ends_high):
                continue
        split, free, pinned, p = _test_split(segment, min_segment, block_length, n_perm, rng)
        shift = segment[split:].mean() - segment[:split].mean()
        alone = _step_beats_line(segment, split)
        riding = False  # a step on a trend: date and size come from the line-plus-step fit
        if not alone and p <= alpha:
            fit = _trend_step(segment, min_segment)
            if fit.beats_line:
                riding, split, shift = True, fit.split, fit.size
        if pinned and p <= max(alpha, EDGE_ALPHA):
            reason = "edge"
        elif p > alpha:
            reason = "evidence"
        elif abs(shift) < min_shift_sd * noise_sd:
            reason = "small"
        elif not (alone or riding):
            reason = "trend"
        else:
            reason = "accepted"
        if (start, stop) == (0, values.size):
            overall_p, rejected_because = p, reason
        if reason == "accepted" and len(found) < max_changepoints:
            found[start + split] = p
            if riding:
                on_trend.add(start + split)
            queue += [(start, start + split), (start + split, stop)]
        elif pinned and p <= TRIM_ALPHA:
            # Cut a suspected break at either end of the whole series off, and search the rest.
            at_start = start == low and free < min_segment
            at_end = stop == high and free > segment.size - min_segment
            if at_start or at_end:
                if p <= max(alpha, EDGE_ALPHA) and edge_break is None:
                    edge_break = start + free
                if at_start:
                    low = start + free
                    queue.append((low, stop))
                else:
                    high = start + free
                    queue.append((start, high))

    accepted = sorted(found)
    margin, reach = min(DATING_MARGIN, min_segment), DATING_REACH * min_segment
    dates = _redate(values, accepted, low, high, margin, reach, frozenset(on_trend))
    p_values = {new: found[old] for old, new in zip(accepted, dates, strict=True)}
    edges = [low, *dates, high]
    # A step on a trend is sized net of the slope, with every other accepted step in the model.
    net = {}
    if on_trend:
        heights = _steps_on_a_common_slope(values[low:high], [at - low for at in dates])
        net = {at: float(h) for at, h in zip(dates, heights, strict=True) if at in on_trend}
    changepoints = []
    shifts_pct = []
    for i, at in enumerate(edges[1:-1], start=1):
        before = values[edges[i - 1] : at].mean()
        after = values[at : edges[i + 1]].mean()
        magnitude = net.get(at, float(after - before))
        changepoints.append(
            Changepoint(date=data.index[at].date(), magnitude=magnitude, p_value=p_values[at])
        )
        shifts_pct.append(None if before == 0 else float(100 * magnitude / abs(before)))

    leftover = values.copy()
    for first, last in zip(edges[:-1], edges[1:], strict=True):
        leftover[first:last] -= values[first:last].mean()
    leftover = leftover[low:high]

    # Moving-block bootstrap p-value via services/inference.py (API.md Wave 5 pin 9).
    active = values[low:high]
    cusum_p: CusumP | None = None
    few_blocks = False
    if flat:
        cusum_p = CusumP(value=1.0, resamples=n_perm, floor_hit=False, block_length=1)
    elif active.size >= 8 and n_perm >= 99 and np.ptp(active) > 0:
        boot_block = _robust_block_length_ar1(active)
        bb = block_bootstrap_test(active, block_length=boot_block, n_resamples=n_perm, seed=seed)
        cusum_p = CusumP(
            value=bb.p_value,
            resamples=bb.n_resamples,
            floor_hit=bb.hit_floor,
            block_length=bb.block_length,
        )
        few_blocks = bb.few_blocks
        overall_p = bb.p_value
        if changepoints and bb.p_value > alpha:
            # Autocorrelation-adjusted block bootstrap does not confirm the candidate shift.
            changepoints = []
            shifts_pct = []
            rejected_because = "evidence"
            leftover = active - active.mean()
        elif changepoints:
            first_cp = changepoints[0]
            changepoints[0] = Changepoint(
                date=first_cp.date, magnitude=first_cp.magnitude, p_value=bb.p_value
            )
    else:
        cusum_p = CusumP(
            value=overall_p,
            resamples=n_perm,
            floor_hit=overall_p <= 1.0 / (n_perm + 1) + 1e-12,
            block_length=block_length,
        )

    scatter = float(np.sum(leftover**2))
    autocorrelation = 0.0 if flat or scatter == 0 else float(leftover[1:] @ leftover[:-1] / scatter)
    persistent = autocorrelation > MAX_AUTOCORRELATION
    p_text = _format_cusum_p(cusum_p, overall_p)

    statistics: dict[str, float | None] = {
        "n_changepoints": len(changepoints),
        "p_value": overall_p,
        "noise_sd": noise_sd,
        "lag1_autocorrelation": autocorrelation,
        "n": values.size,
    }
    if cusum_p is not None and cusum_p.block_length is not None:
        statistics["block_length"] = float(cusum_p.block_length)
    around = data.index[peak].date().isoformat()
    if changepoints:
        i = int(np.argmax([abs(c.magnitude) for c in changepoints]))
        main, pct = changepoints[i], shifts_pct[i]
        main_p_text = _format_cusum_p(cusum_p, main.p_value) if i == 0 else format_p(main.p_value)
        moved = "rose" if main.magnitude > 0 else "fell"
        relative = "" if pct is None else f" ({abs(pct):.0f}%)"
        if few_blocks:
            headline = f"Possible level shift around {main.date.isoformat()} (tentative)"
            takeaway = (
                f"The level {moved} by {format_change(abs(main.magnitude), unit)}{relative} from "
                f"{main.date.isoformat()} ({main_p_text}), but fewer than {MIN_BLOCKS} moving "
                "blocks fit in this persistent series so the p-value is optimistic."
            )
        else:
            headline = f"A level shift began around {main.date.isoformat()}"
            takeaway = (
                f"The level {moved} by {format_change(abs(main.magnitude), unit)}{relative} from "
                f"{main.date.isoformat()} ({main_p_text})."
            )
        if len(changepoints) > 1:
            takeaway += f" {len(changepoints)} shifts were detected in total."
        if edge_break is not None:
            takeaway += (
                f" A possible further break around {data.index[edge_break].date().isoformat()} is "
                "too close to the end of the series to date."
            )
        if data.index.get_loc(pd.Timestamp(main.date)) in net:
            takeaway += (
                " The step sits on a trend: its size is net of the slope, and the p-value is for "
                "a change in level overall (the drift included), not for the step alone."
            )
        action = _shift_action(metric, main.date.isoformat())
        statistics |= {"shift": main.magnitude, "shift_pct": pct, "shift_p_value": main.p_value}
    elif rejected_because == "edge":
        headline = "A possible shift near the edge of the series cannot be dated yet"
        takeaway = (
            f"The strongest break is around {around}, within {min_segment} periods of an end "
            f"({p_text})."
        )
        action = "Check the chart around that date, and re-run once more periods are available."
    elif rejected_because == "trend":
        headline = "The level moves, but not as one clean step"
        takeaway = (
            "A trend explains the series well enough without a single step "
            f"({p_text} for a change in level), so no changepoint is reported."
        )
        action = "Examine the trend; a small step riding on it could not be isolated."
    elif rejected_because == "small":
        headline = "Only a very small level change was found"
        takeaway = (
            f"The break around {around} is smaller than the period-to-period noise "
            f"({p_text}), so no changepoint is reported."
        )
        action = "No intervention is indicated on size alone; keep monitoring."
    else:
        headline = "No level shift detected"
        takeaway = (
            f"No single step stands out from the series' variation ({p_text}). "
            "Temporary spikes and very recent changes may not register."
        )
        action = _quiet_action(metric)
        if level is None:
            headline = "No level shift detected in the series supplied"
            takeaway += " On model residuals this does not rule out a step absorbed by the trend."
    if few_blocks and changepoints:
        action += (
            f" Because fewer than {MIN_BLOCKS} bootstrap blocks fit in this persistent series, "
            "the block-bootstrap p-value is optimistic (false-alarm rate 13-16% instead of 5%); "
            "do not call this change clear on the CUSUM test alone."
        )
    elif persistent and changepoints:
        action += " The series is strongly autocorrelated, so treat the shift as tentative."

    checks = [
        assumption("Series varies", not flat, "Constant series." if flat else "It varies."),
        assumption(
            "Weak autocorrelation",
            not persistent,
            f"Lag-1 autocorrelation {autocorrelation:.2f} around the segment means; "
            "moving-block bootstrap adapts the block length to short-range persistence.",
        ),
    ]
    if cusum_p is not None and cusum_p.block_length is not None and not flat:
        n_blocks = active.size / cusum_p.block_length
        checks.append(
            assumption(
                "Enough bootstrap blocks",
                not few_blocks,
                (
                    f"Only {n_blocks:.1f} moving blocks of length {cusum_p.block_length} fit in "
                    f"{active.size} periods (minimum {MIN_BLOCKS}); p-values are optimistic "
                    "(false-alarm rate 13-16% instead of 5%), so do not treat a shift as clear "
                    "on this test alone."
                    if few_blocks
                    else f"{n_blocks:.1f} moving blocks of length {cusum_p.block_length} across "
                    f"{active.size} periods (minimum {MIN_BLOCKS})."
                ),
            )
        )
    checks.append(
        assumption(
            "Changes are abrupt, lasting level shifts",
            True,
            "Assumed. Steps against a trend, reverting shifts and evenly spaced steps can "
            "be missed; a very fast smooth transition or a sharp bend can read as a step.",
        )
    )

    used_block = (
        cusum_p.block_length
        if cusum_p is not None and cusum_p.block_length is not None
        else block_length
    )
    interpretation = build_interpretation(
        headline=headline,
        takeaway=takeaway,
        action=action,
        test="CUSUM changepoint detection with moving-block bootstrap p-values",
        statistics=statistics,
        assumptions=checks,
        notes=(
            f"{n_perm} seeded moving-block bootstrap resamples (block length {used_block}); "
            f"acceptance needs p <= {alpha:g} and a shift of at least {min_shift_sd:g} noise "
            "standard deviations. Accepted shifts are then dated by least squares between their "
            f"neighbours, within {DATING_REACH * min_segment} periods of the split that was "
            "tested; p-values refer to that split."
            + (
                " A step on a trend (one a step alone cannot beat a straight line on) is instead "
                "dated and sized by a line-plus-step fit, which must beat a line and a quadratic; "
                "its p-value is the test for any change in level."
                if net and changepoints
                else ""
            )
            + ("" if level is not None else " Shift sizes refer to the series supplied.")
        ),
    )
    return CusumResult(
        changepoints,
        data.index[peak],
        overall_p,
        path.tolist(),
        noise_sd,
        interpretation,
        cusum_p,
        few_blocks,
        on_trend=frozenset(data.index[at].date() for at in net) & {c.date for c in changepoints},
    )


# --- Level-shift intervention & variance change ---------------------------------------------


def fit_level_shift(
    series: pd.Series,
    dates: Sequence[dt.date],
    *,
    seasonal_period: int = 7,
    alpha: float = 0.05,
) -> tuple[LevelShift, np.ndarray]:
    """Fit an explicit step-intervention OLS model with Newey-West HAC standard errors.

    Model:
        y_t = beta_0 + sum_{m=1}^{p-1} gamma_m I(t mod p = m)
              + beta_t * t_centered + sum_j delta_j I(t >= tau_j).
    Seasonal indicators are included when `seasonal_period >= 2` and at least two full cycles
    are observed, followed by a centred linear trend column (`t_centered`) so steady drift is not
    absorbed into the step size. The Newey-West Bartlett lag follows the standard
    floor(4 * (n / 100)^(2/9)) rule with small-sample degrees-of-freedom correction and
    t-quantiles.

    Returns `(level_shift, step_component)` where `level_shift` reports the first changepoint's
    size and 1 - alpha CI (`removed_from_stl=True`), and `step_component` is the fitted piecewise
    step vector to subtract before STL so LOESS does not smear the jump backward.
    """
    if not 0 < alpha < 1:
        raise ValueError("alpha must be strictly between 0 and 1")
    if not dates:
        raise ValueError("at least one changepoint date is required")
    data = _dated(series).dropna()
    n = len(data)
    indices: list[int] = []
    date_list = [ts.date() for ts in data.index]
    for when in dates:
        try:
            idx = date_list.index(when)
        except ValueError as exc:
            raise ValueError(f"changepoint date {when.isoformat()} is not in the series") from exc
        if idx <= 0 or idx >= n:
            raise ValueError(f"changepoint date {when.isoformat()} must lie strictly inside series")
        indices.append(idx)

    y = data.to_numpy(dtype=float)
    t = np.arange(n, dtype=float)
    cols: list[np.ndarray] = [np.ones(n, dtype=float)]
    if seasonal_period >= 2 and n >= 2 * seasonal_period:
        for phase in range(1, seasonal_period):
            cols.append((t % seasonal_period == phase).astype(float))
    if n > len(cols) + len(indices) + 1:
        cols.append((t - float(np.mean(t))) / max(float(n - 1), 1.0))
    step_start = len(cols)
    step_cols = [(t >= idx).astype(float) for idx in indices]
    cols.extend(step_cols)
    design = np.column_stack(cols)

    maxlags = max(1, int(math.floor(4.0 * (n / 100.0) ** (2.0 / 9.0))))
    maxlags = min(maxlags, max(1, n - design.shape[1] - 1))
    fitted = OLS(y, design).fit(
        cov_type="HAC", cov_kwds={"maxlags": maxlags, "use_correction": True}, use_t=True
    )
    deltas = np.asarray(fitted.params[step_start:], dtype=float)
    size = float(deltas[0])
    se = float(fitted.bse[step_start])
    resid_scale = float(np.max(np.abs(fitted.resid))) if fitted.resid.size else 0.0
    max_y = max(float(np.max(np.abs(y))), 1.0)
    if not math.isfinite(se) or se <= 0 or resid_scale <= 1e-12 * max_y:
        ci_low = ci_high = size
    else:
        ci = np.asarray(fitted.conf_int(alpha=alpha)[step_start], dtype=float)
        ci_low, ci_high = float(ci[0]), float(ci[1])
    step_component = np.zeros(n, dtype=float)
    for delta, col in zip(deltas, step_cols, strict=True):
        step_component += float(delta) * col
    return (
        LevelShift(
            date=dates[0],
            size=size,
            ci_low=ci_low,
            ci_high=ci_high,
            removed_from_stl=True,
        ),
        step_component,
    )


def _detect_variance_change_detail(
    resid: pd.Series,
    *,
    min_segment: int = 14,
    alpha: float = VARIANCE_ALPHA,
    n_resamples: int = VARIANCE_RESAMPLES,
    seed: int = SEED,
) -> tuple[VarianceChange | None, bool]:
    """Run Brown-Forsythe moving-block bootstrap spread test and report `few_blocks`."""
    if not 0 < alpha < 1:
        raise ValueError("alpha must be strictly between 0 and 1")
    data = _dated(resid).dropna()
    n = len(data)
    if n < 2 * min_segment:
        return None, False
    values = data.to_numpy(dtype=float)
    abs_dev = np.abs(values - np.median(values))
    if np.ptp(abs_dev) == 0:
        return VarianceChange(detected=False, date=None, ratio=None, p_value=1.0), False
    path = np.abs(_cusum(abs_dev))[:-1]
    window = slice(min_segment - 1, n - min_segment)
    split = min_segment + int(np.argmax(path[window]))
    centered = abs_dev.copy()
    centered[:split] -= abs_dev[:split].mean()
    centered[split:] -= abs_dev[split:].mean()
    boot_block = block_length_ar1(centered) if n >= 8 and np.ptp(centered) > 0 else 1
    bt = block_bootstrap_test(abs_dev, block_length=boot_block, n_resamples=n_resamples, seed=seed)
    sd_before = float(np.std(values[:split], ddof=1)) if split >= 2 else 0.0
    sd_after = float(np.std(values[split:], ddof=1)) if (n - split) >= 2 else 0.0
    ratio = None if sd_before <= 0 else sd_after / sd_before
    suppressed = bool(bt.p_value <= alpha and ratio is not None and bt.few_blocks)
    detected = bool(bt.p_value <= alpha and ratio is not None and not bt.few_blocks)
    return (
        VarianceChange(
            detected=detected,
            date=data.index[split].date() if detected else None,
            ratio=ratio,
            p_value=bt.p_value,
        ),
        suppressed,
    )


def detect_variance_change(
    resid: pd.Series,
    *,
    min_segment: int = 14,
    alpha: float = VARIANCE_ALPHA,
    n_resamples: int = VARIANCE_RESAMPLES,
    seed: int = SEED,
) -> VarianceChange | None:
    """Detect a sustained change in residual spread (volatility) without max-selection bias.

    Applies the moving-block bootstrap CUSUM test (`inference.block_bootstrap_test`) to the
    Brown-Forsythe absolute deviations |r_t - median(r)| (robust to heavy tails and
    autocorrelation). Equivalent to an autocorrelation-robust Inclan-Tiao (1994) CUSUM-of-spread
    test; returns None when the series is shorter than `2 * min_segment`.
    """
    result, _ = _detect_variance_change_detail(
        resid, min_segment=min_segment, alpha=alpha, n_resamples=n_resamples, seed=seed
    )
    return result


# --- Forecast -------------------------------------------------------------------------------


def _fit_ets(
    data: pd.Series,
    period: int,
    *,
    trend_candidates: tuple[bool, ...] = (False, True),
    maxiter: int = 1000,
):
    """Fit additive-error ETS candidates and keep the lowest AICc."""
    seasonal = period >= 2 and len(data) >= 2 * period + 5
    season = {"seasonal": "add", "seasonal_periods": period} if seasonal else {}
    fits = []
    for trend in trend_candidates:
        shape = {"trend": "add", "damped_trend": True} if trend else {}
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            result = ETSModel(data, error="add", **shape, **season).fit(disp=False, maxiter=maxiter)
        if math.isfinite(result.aicc):
            fits.append((result, f"ETS(A,{'Ad' if trend else 'N'},{'A' if seasonal else 'N'})"))
    if not fits:
        raise InsufficientDataError("exponential smoothing could not be fitted to this series")
    return min(fits, key=lambda fit: fit[0].aicc)


def backtest_forecast(
    series: pd.Series,
    horizon: int = 30,
    *,
    period: int = 7,
    max_windows: int = MAX_BACKTEST_WINDOWS,
    model_trend: bool | None = None,
) -> Backtest | None:
    """Rolling-origin empirical coverage of ETS 80% and 95% prediction intervals.

    Refits `_fit_ets` strictly on `data[:origin]` at up to `max_windows` evenly spaced origins
    and measures the share of held-out observations landing inside each prediction band.
    Returns None when the series is constant or too short for an out-of-sample split.
    """
    if horizon < 1:
        raise ValueError("horizon must be at least 1")
    data, _, _ = _regular(series)
    values = data.to_numpy(dtype=float)
    n = values.size
    min_train = max(RELIABLE_FORECAST_N, 4 * period) if period >= 2 else max(12, MIN_FORECAST_N)
    if n < min_train + 1 or np.ptp(values) == 0:
        return None
    bt_horizon = min(horizon, max(1, (n - min_train) // 2))
    max_origin = n - bt_horizon
    if max_origin < min_train:
        return None
    available = max_origin - min_train + 1
    n_win = min(max_windows, available)
    origins = sorted({int(o) for o in np.linspace(min_train, max_origin, n_win, dtype=int)})
    candidates = (model_trend,) if model_trend is not None else (False, True)
    in80 = in95 = total = succeeded = 0
    for origin in origins:
        train = data.iloc[:origin]
        if np.ptp(train.to_numpy()) == 0:
            continue
        try:
            fit, _ = _fit_ets(train, period, trend_candidates=candidates, maxiter=250)
            pred = fit.get_prediction(start=origin, end=origin + bt_horizon - 1)
            wide = pred.summary_frame(alpha=0.05)
            narrow = pred.summary_frame(alpha=0.2)
        except (InsufficientDataError, ValueError, np.linalg.LinAlgError):
            continue
        actual = values[origin : origin + bt_horizon]
        lo80, hi80 = np.asarray(narrow["pi_lower"]), np.asarray(narrow["pi_upper"])
        lo95, hi95 = np.asarray(wide["pi_lower"]), np.asarray(wide["pi_upper"])
        if not (
            np.isfinite(lo80).all()
            and np.isfinite(hi80).all()
            and np.isfinite(lo95).all()
            and np.isfinite(hi95).all()
        ):
            continue
        in80 += int(np.sum((actual >= lo80) & (actual <= hi80)))
        in95 += int(np.sum((actual >= lo95) & (actual <= hi95)))
        total += actual.size
        succeeded += 1
    if total == 0:
        return None
    return Backtest(
        coverage_80=in80 / total,
        coverage_95=in95 / total,
        windows=succeeded,
        horizon=bt_horizon,
    )


def _forecast_caveats(
    full_data: pd.Series,
    fit_data: pd.Series,
    forecast_points: list[ForecastPoint],
    changepoints: list[Changepoint],
    backtest: Backtest | None,
) -> list[str]:
    """Honest limitations of the short-term ETS forecast (history length, holidays, regime)."""
    caveats: list[str] = []
    span_days = int((full_data.index[-1] - full_data.index[0]).days) + 1
    if span_days < 730:
        approx_months = round(span_days / 30.4375)
        length_label = f"{approx_months} months" if approx_months >= 2 else f"{span_days} days"
        caveats.append(f"{length_label} of data: no annual or holiday seasonality is modelled.")
        touches_holiday = any(pt.date.month in (11, 12) for pt in forecast_points)
        if touches_holiday:
            caveats.append(
                "Forecast extends into the Black Friday / December holiday window, which is not "
                "modelled without multi-year history; expect wider actual swings."
            )
        else:
            caveats.append(
                "Holiday and peak retail periods (such as Black Friday and December) are not "
                "captured without multi-year history."
            )
    if changepoints:
        if fit_data.index[0] > full_data.index[0]:
            caveats.append(
                f"Fitted on the post-break segment from {fit_data.index[0].date().isoformat()} "
                f"only ({len(fit_data)} periods), assuming the new regime continues."
            )
        else:
            caveats.append(
                f"Fewer than {MIN_FORECAST_N} periods follow the "
                f"{changepoints[-1].date.isoformat()} level shift, so the forecast uses the full "
                "series."
            )
    if backtest is not None and (backtest.coverage_95 < 0.85 or backtest.coverage_80 < 0.65):
        caveats.append(
            f"Rolling-origin backtest covered {backtest.coverage_80:.0%} (target 80%) and "
            f"{backtest.coverage_95:.0%} (target 95%) of held-out points; prediction bands may "
            "be narrower than nominal."
        )
    return caveats


def forecast(
    series: pd.Series, horizon: int = 30, *, period: int = 7, unit: Unit | None = None
) -> ForecastResult:
    """Forecast with additive-error exponential smoothing (statsmodels ETS).

    Candidates with and without a damped trend compete on AICc; additive seasonality is used when
    at least two cycles are available. Intervals are the model's analytic 80% and 95% prediction
    intervals. A constant series is carried forward with zero-width intervals.
    """
    if horizon < 1:
        raise ValueError("horizon must be at least 1")
    data, step, n_filled = _regular(series)
    if len(data) < MIN_FORECAST_N:
        raise InsufficientDataError(f"forecasting needs at least {MIN_FORECAST_N} periods")
    values = data.to_numpy()
    dates = [data.index[-1] + step * (i + 1) for i in range(horizon)]
    checks = [
        assumption(
            "Complete series",
            n_filled == 0,
            "No gaps." if n_filled == 0 else f"{n_filled} gaps filled by interpolation.",
        ),
        assumption(
            f"At least {RELIABLE_FORECAST_N} periods",
            values.size >= RELIABLE_FORECAST_N,
            f"{values.size} periods; intervals from short series are too narrow.",
        ),
    ]
    if np.ptp(values) == 0:
        model, aicc, resid_sd = "constant", None, 0.0
        mean = lo80 = hi80 = lo95 = hi95 = np.full(horizon, values[0])
        checks.append(assumption("Series varies", False, "Constant series: no uncertainty."))
    else:
        result, model = _fit_ets(data, period)
        prediction = result.get_prediction(start=values.size, end=values.size + horizon - 1)
        wide, narrow = prediction.summary_frame(alpha=0.05), prediction.summary_frame(alpha=0.2)
        mean = np.asarray(wide["mean"], dtype=float)
        lo95, hi95 = np.asarray(wide["pi_lower"]), np.asarray(wide["pi_upper"])
        lo80, hi80 = np.asarray(narrow["pi_lower"]), np.asarray(narrow["pi_upper"])
        resid = np.asarray(result.resid, dtype=float)
        aicc, resid_sd = float(result.aicc), float(np.std(resid, ddof=1))
        converged = bool(result.mle_retvals.get("converged", False))
        checks.append(
            assumption(
                "Optimizer converged",
                converged,
                "The model fit converged." if converged else "Treat the intervals with caution.",
            )
        )
        lags = max(1, min(2 * period, resid.size // 5))
        ljung = float(acorr_ljungbox(resid, lags=[lags])["lb_pvalue"].iloc[0])
        checks.append(
            assumption(
                "Uncorrelated one-step errors",
                math.isfinite(ljung) and ljung >= 0.05,
                f"Ljung-Box at {lags} lags, {format_p(ljung)}.",
            )
        )
    points = [
        ForecastPoint(
            date=day.date(),
            mean=float(mean[i]),
            lo80=float(lo80[i]),
            hi80=float(hi80[i]),
            lo95=float(lo95[i]),
            hi95=float(hi95[i]),
        )
        for i, day in enumerate(dates)
    ]
    average = float(np.mean(mean))
    last = points[-1]
    interpretation = build_interpretation(
        headline=(
            f"Expected level over the next {horizon} periods: about {format_number(average, unit)}"
        ),
        takeaway=(
            f"By {last.date.isoformat()} the forecast is {format_number(last.mean, unit)}, "
            f"with 95% of outcomes expected between {format_number(last.lo95, unit)} "
            f"and {format_number(last.hi95, unit)}."
        ),
        action="Plan against the interval, and refit if new observations fall outside it.",
        test=f"Exponential smoothing {model} forecast with 80% and 95% prediction intervals",
        statistics={
            "mean_forecast": average,
            "resid_sd": resid_sd,
            "aicc": aicc,
            "horizon": horizon,
            "n": values.size,
        },
        assumptions=checks,
        notes="Intervals assume the fitted pattern continues; they cannot foresee new shocks.",
    )
    return ForecastResult(points, model, aicc, resid_sd, n_filled, interpretation)


# --- Combined analysis ----------------------------------------------------------------------


def analyze_timeseries(
    series: pd.Series,
    freq: Literal["D", "W"] = "D",
    horizon: int = 30,
    *,
    seed: int = SEED,
    unit: Unit | None = None,
    metric: str | None = None,
) -> TimeseriesAnalysis:
    """STL, moving-block bootstrap CUSUM changepoints, level-shift intervention, variance-change
    check, post-break ETS forecast and rolling-origin backtest, with settings per `freq`.

    Daily data use a 7-day cycle and 14-period minimum segments. Weekly data are decomposed with
    a 4-week cycle, forecast without seasonality, and use 6-period minimum segments. When level
    shifts are detected, an explicit step intervention is fitted and subtracted before re-running
    STL so the trend does not smear backward, and ETS is fitted on the post-break segment. Raises
    InsufficientDataError only when the series is too short for STL (two cycles).
    """
    if freq not in FREQUENCIES:
        raise ValueError("freq must be 'D' or 'W'")
    if horizon < 1:  # checked here because short series never reach `forecast`
        raise ValueError("horizon must be at least 1")
    period, season, block, min_segment = FREQUENCIES[freq]
    data, step, _ = _regular(series)
    expected = pd.Timedelta(days=1 if freq == "D" else 7)
    if step != expected:
        raise ValueError(f"freq {freq!r} expects dates {expected.days} day(s) apart")
    stl_initial = stl_decompose(series, period, unit=unit)
    checks = list(stl_initial.interpretation.details.assumptions)
    statistics = dict(stl_initial.interpretation.details.statistics)
    tests = [stl_initial.interpretation.details.test]
    notes = []

    changepoints: list[Changepoint] = []
    cusum_p: CusumP | None = None
    few_blocks = False
    on_trend_dates: frozenset[dt.date] = frozenset()
    if len(stl_initial.points) >= 2 * min_segment:
        shifts = cusum_changepoints(
            stl_initial.resid,
            level=stl_initial.deseasonalized,
            block_length=block,
            min_segment=min_segment,
            seed=seed,
            unit=unit,
            metric=metric,
        )
        changepoints = shifts.changepoints
        cusum_p = shifts.cusum_p
        few_blocks = shifts.few_blocks
        on_trend_dates = shifts.on_trend
        executive = shifts.interpretation.executive
        headline, takeaway, action = executive.headline, executive.takeaway, executive.action
        checks += shifts.interpretation.details.assumptions
        statistics |= shifts.interpretation.details.statistics
        tests.append(shifts.interpretation.details.test)
        notes.append(shifts.interpretation.details.notes)
    else:
        headline = "Too short a series to look for level shifts"
        takeaway = stl_initial.interpretation.executive.takeaway
        action = f"Widen the date range to at least {2 * min_segment} periods."
        checks.append(
            assumption(
                "Long enough for changepoint detection",
                False,
                f"{len(stl_initial.points)} periods; {2 * min_segment} are needed.",
            )
        )

    # Explicit level-shift intervention and step-removed STL (Wave 5 pin 9).
    level_shift: LevelShift | None = None
    stl_points = stl_initial.points
    if changepoints:
        level_shift, step_component = fit_level_shift(
            data, [cp.date for cp in changepoints], seasonal_period=season
        )
        adjusted = pd.Series(data.to_numpy(dtype=float) - step_component, index=data.index)
        stl_clean = stl_decompose(adjusted, period, unit=unit)
        stl_points = [
            StlPoint(
                date=pt.date,
                observed=float(data.iloc[i]),
                trend=float(pt.trend + step_component[i]),
                seasonal=pt.seasonal,
                resid=pt.resid,
            )
            for i, pt in enumerate(stl_clean.points)
        ]
        statistics |= {
            "seasonal_strength": stl_clean.seasonal_strength,
            "trend_strength": stl_clean.trend_strength,
            "resid_sd": stl_clean.interpretation.details.statistics["resid_sd"],
            "level_shift": level_shift.size,
            "level_shift_ci_low": level_shift.ci_low,
            "level_shift_ci_high": level_shift.ci_high,
        }
        notes.append(
            "Explicit trend- and seasonal-adjusted level-shift intervention "
            f"({format_change(level_shift.size, unit)}, 95% CI "
            f"[{format_change(level_shift.ci_low, unit)}, "
            f"{format_change(level_shift.ci_high, unit)}]) was removed before STL so the trend "
            "does not smear backward."
        )
        # Keep executive prose consistent with the trend- and weekday-adjusted intervention size
        # while still disclosing the raw deseasonalized mean shift used by CUSUM. A step on a
        # trend has no such raw figure (its CUSUM size is already net of the slope).
        if not few_blocks:
            moved = "rose" if level_shift.size > 0 else "fell"
            p_text = _format_cusum_p(cusum_p, changepoints[0].p_value)
            ci_lo_txt = format_change(level_shift.ci_low, unit)
            ci_hi_txt = format_change(level_shift.ci_high, unit)
            if changepoints[0].date in on_trend_dates:
                basis = (
                    f"{p_text}, which tests for any change in level, the drift included, "
                    "not for the step alone"
                )
            else:
                raw_txt = format_change(abs(changepoints[0].magnitude), unit)
                basis = f"{p_text}; raw deseasonalized mean shift {raw_txt}"
            takeaway = (
                f"The trend- and weekday-adjusted level {moved} by "
                f"{format_change(abs(level_shift.size), unit)} "
                f"(95% CI [{ci_lo_txt}, {ci_hi_txt}]) from {level_shift.date.isoformat()} "
                f"({basis})."
            )

    # Variance-change test on final STL residuals (Wave 5 pin 9).
    final_resid = pd.Series([pt.resid for pt in stl_points], index=data.index)
    variance_change, variance_suppressed = _detect_variance_change_detail(
        final_resid, min_segment=min_segment, seed=seed
    )
    if variance_change is not None:
        if variance_change.ratio is not None:
            statistics["variance_ratio"] = variance_change.ratio
        if variance_change.p_value is not None:
            statistics["variance_p_value"] = variance_change.p_value
        ratio_txt = (
            f"SD ratio {variance_change.ratio:.2f}"
            if variance_change.ratio is not None
            else "SD ratio n/a"
        )
        var_floor = 1.0 / (VARIANCE_RESAMPLES + 1)
        var_p_txt = (
            f"p < {var_floor:.3f}, {VARIANCE_RESAMPLES} resamples"
            if variance_change.p_value is not None and variance_change.p_value <= var_floor + 1e-12
            else format_p(variance_change.p_value)
        )
        if variance_change.detected and variance_change.date is not None:
            var_note = (
                f"Residual spread changed around {variance_change.date.isoformat()} "
                f"({ratio_txt}, {var_p_txt})."
            )
        elif variance_suppressed:
            var_note = (
                f"Spread-change test suppressed: fewer than {MIN_BLOCKS} moving blocks fit "
                f"in the residual series ({ratio_txt}, {var_p_txt})."
            )
        else:
            var_note = f"No sustained shift in residual spread detected ({ratio_txt}, {var_p_txt})."
        checks.append(
            assumption(
                "Constant residual spread",
                not variance_change.detected and not variance_suppressed,
                var_note,
            )
        )
        if variance_change.detected and variance_change.date is not None:
            takeaway += (
                f" Residual spread also shifted around {variance_change.date.isoformat()} "
                f"({ratio_txt}, {var_p_txt})."
            )

    points: list[ForecastPoint] = []
    forecast_fit_from: dt.date | None = None
    backtest: Backtest | None = None
    caveats: list[str] = []
    if len(stl_points) >= MIN_FORECAST_N:
        fit_series = data
        if changepoints:
            post_break = data[data.index >= pd.Timestamp(changepoints[-1].date)]
            if len(post_break) >= MIN_FORECAST_N:
                fit_series = post_break
        ahead = forecast(fit_series, horizon, period=season, unit=unit)
        points = ahead.points
        forecast_fit_from = fit_series.index[0].date()
        backtest = backtest_forecast(fit_series, horizon, period=season, model_trend=None)
        caveats = _forecast_caveats(data, fit_series, points, changepoints, backtest)
        takeaway += f" {ahead.interpretation.executive.takeaway}"
        checks += ahead.interpretation.details.assumptions
        ahead_statistics = dict(ahead.interpretation.details.statistics)
        if "resid_sd" in ahead_statistics:  # `resid_sd` stays the STL residual spread
            ahead_statistics["forecast_resid_sd"] = ahead_statistics.pop("resid_sd")
        statistics |= ahead_statistics
        if backtest is not None:
            statistics |= {
                "backtest_coverage_80": backtest.coverage_80,
                "backtest_coverage_95": backtest.coverage_95,
                "backtest_windows": float(backtest.windows),
            }
        tests.append(ahead.interpretation.details.test)
        notes.append(ahead.interpretation.details.notes)
    else:
        checks.append(
            assumption(
                "Long enough to forecast",
                False,
                f"{len(stl_points)} periods; {MIN_FORECAST_N} are needed.",
            )
        )
    statistics["n"] = len(stl_points)
    unique = {check.name: check for check in checks}
    interpretation = build_interpretation(
        headline=headline,
        takeaway=takeaway,
        action=action,
        test="; ".join(tests),
        statistics=statistics,
        assumptions=unique.values(),
        notes=" ".join(notes),
    ).model_copy(update={"evidence_level": "descriptive"})
    return TimeseriesAnalysis(
        stl_points,
        changepoints,
        points,
        interpretation,
        level_shift=level_shift,
        cusum_p=cusum_p,
        variance_change=variance_change,
        backtest=backtest,
        forecast_fit_from=forecast_fit_from,
        forecast_caveats=caveats,
        few_blocks=few_blocks,
    )
