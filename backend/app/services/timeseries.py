"""STL decomposition, CUSUM changepoints and exponential smoothing forecasts.

Series are pandas Series indexed by date, at a fixed spacing (daily, weekly, ...). A missing date
is treated as a missing observation, so callers must fill in true zeros (e.g. days without orders).
"""

import math
import warnings
from dataclasses import dataclass
from typing import Literal

import numpy as np
import pandas as pd
from scipy import stats
from statsmodels.stats.diagnostic import acorr_ljungbox
from statsmodels.tsa.exponential_smoothing.ets import ETSModel
from statsmodels.tsa.seasonal import STL

from app.schemas import Changepoint, ForecastPoint, Interpretation, StlPoint
from app.services import SEED, InsufficientDataError, to_float_array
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
SEASONAL_ALPHA = 0.01
MAX_AUTOCORRELATION = 0.5
EDGE_ALPHA = 0.05  # a break too close to an end is only ever reported as "possible"
TRIM_ALPHA = 0.2  # a pinned peak this unusual is cut off, so it cannot hide interior shifts
DATING_MARGIN = 3  # fewest periods a re-dated shift leaves between itself and an end or shift
DATING_REACH = 2  # farthest a shift is re-dated from its CUSUM split, in minimum segments
DATING_ROUNDS = 10  # most passes of re-dating over the changepoints; they settle well before
# Per frequency: STL period, forecast season (1 = none), CUSUM block and minimum segment.
FREQUENCIES = {"D": (7, 7, 7, 14), "W": (4, 1, 4, 6)}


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
    accepted; `cusum` is the cumulative sum of deviations from the mean.
    """

    changepoints: list[Changepoint]
    peak_date: pd.Timestamp
    p_value: float
    cusum: list[float]
    noise_sd: float
    interpretation: Interpretation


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
    """A two-level step must leave less squared error than a straight-line trend."""
    before, after = values[:split], values[split:]
    step = np.sum((before - before.mean()) ** 2) + np.sum((after - after.mean()) ** 2)
    x = np.arange(values.size)
    line = np.sum((values - np.polyval(np.polyfit(x, values, 1), x)) ** 2)
    return bool(step < line)


def _redate(
    values: np.ndarray, splits: list[int], low: int, high: int, margin: int, reach: int
) -> list[int]:
    """Least-squares dates for accepted changepoints within values[low:high].

    One changepoint at a time, with the others held fixed, moves to the split k of the segment
    between its neighbours that leaves the least squared error around two means, at least
    `margin` periods from both neighbours and at most `reach` periods from its detected split.
    With S_k the CUSUM of that segment of n values, the error is SST - S_k^2 n / (k (n - k)) and
    the step is -S_k n / (k (n - k)); only splits that step in the direction of the detected
    shift count. Rounds repeat until nothing moves.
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
                held = np.flatnonzero(start + sizes == at)
                if not held.size or gain.max() > gain[held[0]] * (1 + 1e-12):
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
) -> CusumResult:
    """Detect level shifts with the CUSUM statistic S_k = sum_{i<=k} (x_i - mean(x)).

    x is `level` when given, else `resid`. From an STL fit, pass `level=stl.deseasonalized` to get
    shift sizes in metric units: residuals alone still point at a step, but the trend has absorbed
    its size. Segments are split recursively (binary segmentation). A split is accepted when its
    block-permutation p-value is at most `alpha`, the shift is at least `min_shift_sd` noise
    standard deviations (from first differences), a step fits better than a straight line, and
    the break is not closer than `min_segment` to the segment's edge. Known limits: a step
    riding on a strong trend, a shift that later reverts and several evenly spaced steps can be
    missed; under strong autocorrelation (flagged in the assumptions) p-values are optimistic.
    `date` is the first period of the new level; `magnitude` is mean after minus mean before,
    between neighbouring changepoints. A suspected break at either end of the series is cut off
    and the rest searched again. Without `level`, residual input can locate a step
    (`peak_date`) but cannot be used to accept or reject it; use `analyze_timeseries`.

    The CUSUM splits decide which shifts are accepted, and their p-values. Each accepted shift
    is then re-dated by least squares between its neighbours (`_redate`). The CUSUM split has to
    stay `min_segment` from the ends of its segment and |S_k| favours its middle, so it can fall
    days or weeks from a step near either end. A re-dated shift may come within DATING_MARGIN
    periods of an end or of another shift, but stays within DATING_REACH minimum segments of its
    CUSUM split: farther off, the better fit is usually another feature of the series, which was
    not the one tested. Magnitudes refer to the final dates, p-values to the CUSUM splits. For a
    weak step near the middle of a noisy series, the CUSUM split is on average slightly closer.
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
        if pinned and p <= max(alpha, EDGE_ALPHA):
            reason = "edge"
        elif p > alpha:
            reason = "evidence"
        elif abs(shift) < min_shift_sd * noise_sd:
            reason = "small"
        elif not _step_beats_line(segment, split):
            reason = "trend"
        else:
            reason = "accepted"
        if (start, stop) == (0, values.size):
            overall_p, rejected_because = p, reason
        if reason == "accepted" and len(found) < max_changepoints:
            found[start + split] = p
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
    dates = _redate(values, accepted, low, high, margin, reach)
    p_values = {new: found[old] for old, new in zip(accepted, dates, strict=True)}
    edges = [low, *dates, high]
    changepoints = []
    shifts_pct = []
    for i, at in enumerate(edges[1:-1], start=1):
        before = values[edges[i - 1] : at].mean()
        after = values[at : edges[i + 1]].mean()
        changepoints.append(
            Changepoint(
                date=data.index[at].date(), magnitude=float(after - before), p_value=p_values[at]
            )
        )
        shifts_pct.append(None if before == 0 else float(100 * (after - before) / abs(before)))

    leftover = values.copy()
    for first, last in zip(edges[:-1], edges[1:], strict=True):
        leftover[first:last] -= values[first:last].mean()
    leftover = leftover[low:high]
    scatter = float(np.sum(leftover**2))
    autocorrelation = 0.0 if flat or scatter == 0 else float(leftover[1:] @ leftover[:-1] / scatter)
    persistent = autocorrelation > MAX_AUTOCORRELATION

    statistics: dict[str, float | None] = {
        "n_changepoints": len(changepoints),
        "p_value": overall_p,
        "noise_sd": noise_sd,
        "lag1_autocorrelation": autocorrelation,
        "n": values.size,
    }
    around = data.index[peak].date().isoformat()
    if changepoints:
        i = int(np.argmax([abs(c.magnitude) for c in changepoints]))
        main, pct = changepoints[i], shifts_pct[i]
        moved = "rose" if main.magnitude > 0 else "fell"
        relative = "" if pct is None else f" ({abs(pct):.0f}%)"
        headline = f"A level shift began around {main.date.isoformat()}"
        takeaway = (
            f"The level {moved} by {format_change(abs(main.magnitude), unit)}{relative} from "
            f"{main.date.isoformat()} ({format_p(main.p_value)})."
        )
        if len(changepoints) > 1:
            takeaway += f" {len(changepoints)} shifts were detected in total."
        if edge_break is not None:
            takeaway += (
                f" A possible further break around {data.index[edge_break].date().isoformat()} is "
                "too close to the end of the series to date."
            )
        action = "Review releases, pricing or tracking changes made around that date."
        statistics |= {"shift": main.magnitude, "shift_pct": pct, "shift_p_value": main.p_value}
    elif rejected_because == "edge":
        headline = "A possible shift near the edge of the series cannot be dated yet"
        takeaway = (
            f"The strongest break is around {around}, within {min_segment} periods of an end "
            f"({format_p(overall_p)})."
        )
        action = "Check the chart around that date, and re-run once more periods are available."
    elif rejected_because == "trend":
        headline = "The level moves, but not as one clean step"
        takeaway = (
            "A straight-line trend explains the series at least as well as a single step "
            f"({format_p(overall_p)} for a change in level), so no changepoint is reported."
        )
        action = "Examine the trend; a step riding on it would not be isolated by this test."
    elif rejected_because == "small":
        headline = "Only a very small level change was found"
        takeaway = (
            f"The break around {around} is smaller than the period-to-period noise "
            f"({format_p(overall_p)}), so no changepoint is reported."
        )
        action = "No intervention is indicated on size alone; keep monitoring."
    else:
        headline = "No level shift detected"
        takeaway = (
            f"No single step stands out from the series' variation ({format_p(overall_p)}). "
            "Temporary spikes and very recent changes may not register."
        )
        action = "Keep monitoring, and inspect the chart if you expect a change."
        if level is None:
            headline = "No level shift detected in the series supplied"
            takeaway += " On model residuals this does not rule out a step absorbed by the trend."
    if persistent and changepoints:
        action += " The series is strongly autocorrelated, so treat the shift as tentative."
    interpretation = build_interpretation(
        headline=headline,
        takeaway=takeaway,
        action=action,
        test="CUSUM changepoint detection with block-permutation p-values",
        statistics=statistics,
        assumptions=[
            assumption("Series varies", not flat, "Constant series." if flat else "It varies."),
            assumption(
                "Weak autocorrelation",
                not persistent,
                f"Lag-1 autocorrelation {autocorrelation:.2f} around the segment means; above "
                f"{MAX_AUTOCORRELATION:g} the permutation p-values are too optimistic.",
            ),
            assumption(
                "Changes are abrupt, lasting level shifts",
                True,
                "Assumed. Steps on a strong trend, reverting shifts and evenly spaced steps can "
                "be missed; a very fast smooth transition can read as a step.",
            ),
        ],
        notes=(
            f"{n_perm} seeded permutations of {block_length}-period blocks; acceptance needs "
            f"p <= {alpha:g} and a shift of at least {min_shift_sd:g} noise standard deviations. "
            "Accepted shifts are then dated by least squares between their neighbours, within "
            f"{DATING_REACH * min_segment} periods of the split that was tested; "
            "p-values refer to that split."
            + ("" if level is not None else " Shift sizes refer to the series supplied.")
        ),
    )
    return CusumResult(
        changepoints, data.index[peak], overall_p, path.tolist(), noise_sd, interpretation
    )


# --- Forecast -------------------------------------------------------------------------------


def _fit_ets(data: pd.Series, period: int):
    """Fit additive-error ETS candidates and keep the lowest AICc."""
    seasonal = period >= 2 and len(data) >= 2 * period + 5
    season = {"seasonal": "add", "seasonal_periods": period} if seasonal else {}
    fits = []
    for trend in (False, True):
        shape = {"trend": "add", "damped_trend": True} if trend else {}
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            result = ETSModel(data, error="add", **shape, **season).fit(disp=False, maxiter=1000)
        if math.isfinite(result.aicc):
            fits.append((result, f"ETS(A,{'Ad' if trend else 'N'},{'A' if seasonal else 'N'})"))
    if not fits:
        raise InsufficientDataError("exponential smoothing could not be fitted to this series")
    return min(fits, key=lambda fit: fit[0].aicc)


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
) -> TimeseriesAnalysis:
    """STL, changepoints on the deseasonalized series, and a forecast, with settings per `freq`.

    Daily data use a 7-day cycle and 14-period minimum segments. Weekly data are decomposed with
    a 4-week cycle, forecast without seasonality, and use 6-period minimum segments. Raises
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
    stl = stl_decompose(series, period, unit=unit)
    checks = list(stl.interpretation.details.assumptions)
    statistics = dict(stl.interpretation.details.statistics)
    tests = [stl.interpretation.details.test]
    notes = []

    changepoints: list[Changepoint] = []
    if len(stl.points) >= 2 * min_segment:
        shifts = cusum_changepoints(
            stl.resid,
            level=stl.deseasonalized,
            block_length=block,
            min_segment=min_segment,
            seed=seed,
            unit=unit,
        )
        changepoints = shifts.changepoints
        executive = shifts.interpretation.executive
        headline, takeaway, action = executive.headline, executive.takeaway, executive.action
        checks += shifts.interpretation.details.assumptions
        statistics |= shifts.interpretation.details.statistics
        tests.append(shifts.interpretation.details.test)
        notes.append(shifts.interpretation.details.notes)
    else:
        headline = "Too short a series to look for level shifts"
        takeaway = stl.interpretation.executive.takeaway
        action = f"Widen the date range to at least {2 * min_segment} periods."
        checks.append(
            assumption(
                "Long enough for changepoint detection",
                False,
                f"{len(stl.points)} periods; {2 * min_segment} are needed.",
            )
        )

    points: list[ForecastPoint] = []
    if len(stl.points) >= MIN_FORECAST_N:
        ahead = forecast(series, horizon, period=season, unit=unit)
        points = ahead.points
        takeaway += f" {ahead.interpretation.executive.takeaway}"
        checks += ahead.interpretation.details.assumptions
        ahead_statistics = dict(ahead.interpretation.details.statistics)
        if "resid_sd" in ahead_statistics:  # `resid_sd` stays the STL residual spread
            ahead_statistics["forecast_resid_sd"] = ahead_statistics.pop("resid_sd")
        statistics |= ahead_statistics
        tests.append(ahead.interpretation.details.test)
        notes.append(ahead.interpretation.details.notes)
    else:
        checks.append(
            assumption(
                "Long enough to forecast",
                False,
                f"{len(stl.points)} periods; {MIN_FORECAST_N} are needed.",
            )
        )
    statistics["n"] = len(stl.points)
    unique = {check.name: check for check in checks}
    interpretation = build_interpretation(
        headline=headline,
        takeaway=takeaway,
        action=action,
        test="; ".join(tests),
        statistics=statistics,
        assumptions=unique.values(),
        notes=" ".join(notes),
    )
    return TimeseriesAnalysis(stl.points, changepoints, points, interpretation)
