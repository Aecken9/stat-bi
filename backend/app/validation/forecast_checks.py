# ruff: noqa: E501  (scenario descriptions are prose; they read better unwrapped)
"""Expected-range band and ETS forecast: does the stated interval contain what happens next?"""

from __future__ import annotations

import numpy as np
import pandas as pd
from scipy.signal import lfilter

from app.services import InsufficientDataError
from app.services.timeseries import forecast
from app.services.viz_trend import compute_expected_range
from app.validation.core import (
    COVERAGE_BAND,
    CheckFn,
    CheckResult,
    Context,
    mean_result,
    rep_rng,
)

MODULE_BAND = "Expected-range band"
MODULE_FORECAST = "Forecast interval"


# --- Trailing-window expected range ------------------------------------------------------------


def _months(n: int, start: tuple[int, int] = (2024, 1)) -> list[str]:
    year, month = start
    out = []
    for _ in range(n):
        out.append(f"{year}-{month:02d}")
        month += 1
        if month > 12:
            year, month = year + 1, 1
    return out


def _band_coverage(points: list[dict], actual: dict[str, float], metric: str) -> float:
    entries = compute_expected_range(points, metric)  # type: ignore[arg-type]
    inside = [e.low <= actual[e.period] <= e.high for e in entries]
    return float(np.mean(inside))


def check_expected_range(ctx: Context) -> list[CheckResult]:
    """The trailing-month prediction band on the monthly trend charts."""
    method = "Trailing-window t prediction interval (95%)"
    n_reps = ctx.reps()
    periods = _months(30)
    days = np.array([_days(p) for p in periods])
    out: list[CheckResult] = []

    def run(cid: str, make) -> list[float]:  # noqa: ANN001
        values = []
        for r in range(n_reps):
            rng = rep_rng(cid, r)
            series = make(rng)
            metric = "conversion_pct" if cid == "band-rate" else "revenue"
            points = [{"period": p, metric: v} for p, v in zip(periods, series, strict=True)]
            values.append(_band_coverage(points, dict(zip(periods, series, strict=True)), metric))
        return values

    # Conversion rate: independent monthly values around a steady level.
    values = run("band-rate", lambda rng: rng.normal(3.0, 0.15, 30))
    out.append(
        mean_result(
            ctx, id="band-rate", module=MODULE_BAND, method=method, metric="coverage",
            scenario="Monthly conversion %, steady level with random month-to-month noise (30 months)",
            values=values, band=COVERAGE_BAND,
        )
    )  # fmt: skip
    # Revenue: a steady daily rate times the month's length (the band is calendar-normalized).
    values = run("band-flow", lambda rng: days * rng.normal(1000.0, 60.0, 30))
    out.append(
        mean_result(
            ctx, id="band-flow", module=MODULE_BAND, method=method, metric="coverage",
            scenario="Monthly revenue, steady daily rate x days in the month (28-31), noisy (30 months)",
            values=values, band=COVERAGE_BAND,
        )
    )  # fmt: skip
    # A trending series: the band follows the past, so it lags. Shown, not hidden.
    values = run("band-trend", lambda rng: rng.normal(3.0, 0.15, 30) + 0.06 * np.arange(30))
    out.append(
        mean_result(
            ctx, id="band-trend", module=MODULE_BAND, method=method, metric="coverage",
            scenario="Monthly conversion %, climbing 0.06 points a month with the same noise",
            values=values, band=(0.0, 0.92), role="contrast",
            note="A contrast: a trailing band assumes a steady level, so on a clear trend it "
            "covers less than 95%. That is why a point outside it means 'unusual for the recent "
            "past', not 'broken'.",
        )
    )  # fmt: skip
    return out


def _days(period: str) -> int:
    import calendar

    year, month = (int(x) for x in period.split("-"))
    return calendar.monthrange(year, month)[1]


# --- ETS forecast -----------------------------------------------------------------------------

TRAIN_DAYS, HORIZON = 120, 14
WEEKLY = np.array([8.0, 4.0, 0.0, -4.0, -8.0, 0.0, 2.0])


def _daily_series(rng: np.random.Generator, phi: float) -> np.ndarray:
    n = TRAIN_DAYS + HORIZON
    eps = rng.normal(0, 1, n + 50)
    noise = lfilter([1.0], [1.0, -phi], eps)[50:] * np.sqrt(1 - phi**2) if phi else eps[50:]
    return 200.0 + np.tile(WEEKLY, n // 7 + 1)[:n] + 10.0 * noise


def check_forecast(ctx: Context) -> list[CheckResult]:
    """Share of the next 14 days inside the 80% and 95% forecast intervals (ETS, AICc choice)."""
    method = "ETS forecast, analytic prediction intervals"
    n_reps = ctx.reps("slow")
    out: list[CheckResult] = []
    index = pd.date_range("2026-01-01", periods=TRAIN_DAYS, freq="D")
    for key, phi, scenario in (
        ("fc-iid", 0.0, "Weekly pattern + independent noise, 120 training days, 14 days ahead"),
        (
            "fc-ar1",
            0.5,
            "Weekly pattern + autocorrelated noise (AR(1), phi = 0.5), 120 days, 14 ahead",
        ),
    ):
        in80, in95 = [], []
        for r in range(n_reps):
            values = _daily_series(rep_rng(key, r), phi)
            try:
                result = forecast(pd.Series(values[:TRAIN_DAYS], index=index), HORIZON, period=7)
            except InsufficientDataError:
                continue
            future = values[TRAIN_DAYS:]
            in80.append(
                np.mean([p.lo80 <= v <= p.hi80 for p, v in zip(result.points, future, strict=True)])
            )
            in95.append(
                np.mean([p.lo95 <= v <= p.hi95 for p, v in zip(result.points, future, strict=True)])
            )
        out.append(
            mean_result(
                ctx, id=f"{key}-95", module=MODULE_FORECAST, method=method, metric="coverage",
                scenario=scenario + " (95% interval)", values=in95, band=COVERAGE_BAND,
            )
        )  # fmt: skip
        out.append(
            mean_result(
                ctx, id=f"{key}-80", module=MODULE_FORECAST, method=method, metric="coverage",
                scenario=scenario + " (80% interval)", values=in80, band=(0.77, 0.83),
            )
        )  # fmt: skip
    return out


CHECKS: list[CheckFn] = [check_expected_range, check_forecast]
