"""STL, CUSUM changepoints and ETS forecasts on seeded synthetic series."""

from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest
from statsmodels.tsa.seasonal import STL

from app.schemas import TimeseriesResponse
from app.services import InsufficientDataError, timeseries
from app.services.timeseries import (
    analyze_timeseries,
    cusum_changepoints,
    forecast,
    stl_decompose,
)

WEEK = np.array([-20.0, -10, 0, 5, 10, 20, -5])
STEP_AT = 254  # 2026-08-12 on a series starting 2025-12-01


def daily(values, start="2025-12-01", freq="D") -> pd.Series:
    return pd.Series(values, index=pd.date_range(start, periods=len(values), freq=freq))


def latency(step: float = 170.0, seed: int = 2) -> pd.Series:
    rng = np.random.default_rng(seed)
    values = 820 + np.resize(WEEK, 365) + rng.normal(0, 30, 365)
    values[STEP_AT:] += step
    return daily(values)


# --- STL ------------------------------------------------------------------------------------


def test_stl_recovers_a_pure_weekly_pattern():
    result = stl_decompose(daily(100 + np.resize(WEEK, 70)))
    assert result.seasonal.to_numpy() == pytest.approx(np.resize(WEEK, 70), abs=1e-6)
    assert result.trend.to_numpy() == pytest.approx(100, abs=1e-6)
    assert result.resid.to_numpy() == pytest.approx(0, abs=1e-6)
    assert result.seasonal_strength == pytest.approx(1)


def test_stl_matches_statsmodels_and_is_non_robust_by_default():
    series = latency()
    result = stl_decompose(series)
    reference = STL(series.to_numpy(), period=7, robust=False).fit()
    assert result.robust is False
    assert result.trend.to_numpy() == pytest.approx(reference.trend)
    assert result.seasonal.to_numpy() == pytest.approx(reference.seasonal)
    assert result.resid.to_numpy() == pytest.approx(reference.resid)
    assert (result.trend + result.seasonal + result.resid).to_numpy() == pytest.approx(
        series.to_numpy()
    )
    assert result.deseasonalized.to_numpy() == pytest.approx(series.to_numpy() - reference.seasonal)
    assert "non-robust" in result.interpretation.details.test
    assert result.points[0].date == date(2025, 12, 1)


def test_stl_fills_gaps_and_sorts_dates():
    series = latency()
    holed = series.drop(series.index[[10, 11, 50]]).iloc[::-1]
    result = stl_decompose(holed)
    assert len(result.points) == 365 and result.n_filled == 3
    assert result.observed.iloc[10] == pytest.approx(
        series.iloc[9] + (series.iloc[12] - series.iloc[9]) / 3
    )
    assert not result.interpretation.details.assumptions[1].passed


def test_stl_edge_cases():
    with pytest.raises(InsufficientDataError):
        stl_decompose(daily(np.arange(13.0)))
    with pytest.raises(InsufficientDataError, match="missing"):
        stl_decompose(daily(np.r_[np.arange(20.0), [np.nan] * 10]))
    with pytest.raises(ValueError, match="dates"):
        stl_decompose(pd.Series(np.arange(30.0)))
    with pytest.raises(ValueError, match="unique"):
        stl_decompose(pd.Series([1.0, 2.0], index=pd.to_datetime(["2026-01-01"] * 2)))
    uneven = pd.Series([1.0, 2.0, 3.0], pd.to_datetime(["2026-01-01", "2026-01-03", "2026-01-06"]))
    with pytest.raises(ValueError, match="evenly"):
        stl_decompose(uneven)
    flat = stl_decompose(daily([5.0] * 30))
    assert flat.trend.to_numpy() == pytest.approx(5)
    flat.interpretation.model_dump_json()


# --- CUSUM ----------------------------------------------------------------------------------


def test_cusum_exact_step():
    result = cusum_changepoints(daily([0.0] * 30 + [10.0] * 30))
    (change,) = result.changepoints
    assert change.date == date(2025, 12, 31)  # first day of the new level
    assert change.magnitude == pytest.approx(10)
    assert change.p_value <= 0.005
    assert min(result.cusum) == pytest.approx(-150)  # 30 points at 5 below the mean
    assert result.peak_date == pd.Timestamp("2025-12-31")


def test_stl_residuals_locate_the_latency_step():
    """DATA_SPEC T6: CUSUM on non-robust STL residuals finds the step within 7 days."""
    series = latency()
    stl = stl_decompose(series)
    result = cusum_changepoints(stl.resid)
    assert abs((result.peak_date - series.index[STEP_AT]).days) <= 7
    # Residuals locate the step but cannot size or confirm it, and the wording says so.
    assert result.changepoints == []
    assert result.interpretation.executive.headline.endswith("in the series supplied")
    assert "absorbed by the trend" in result.interpretation.executive.takeaway


def test_level_series_gives_one_changepoint_in_metric_units():
    series = latency()
    stl = stl_decompose(series)
    result = cusum_changepoints(stl.resid, level=stl.deseasonalized)
    (change,) = result.changepoints
    assert abs((change.date - series.index[STEP_AT].date()).days) <= 2
    level = stl.deseasonalized
    after = level[level.index >= pd.Timestamp(change.date)].mean()
    before = level[level.index < pd.Timestamp(change.date)].mean()
    assert change.magnitude == pytest.approx(after - before)
    assert change.magnitude == pytest.approx(170, abs=10)
    assert change.p_value == pytest.approx(0.001)
    assert result.noise_sd == pytest.approx(30, rel=0.25)
    assert change.date.isoformat() in result.interpretation.executive.headline
    assert result.interpretation.details.statistics["shift_pct"] == pytest.approx(20.7, abs=1.5)
    TimeseriesResponse(
        stl=stl.points,
        changepoints=result.changepoints,
        forecast=forecast(series).points,
        interpretation=result.interpretation,
        sql=[],
    ).model_dump_json()


def test_no_changepoints_in_stationary_noise():
    flagged = 0
    for seed in range(20):
        stl = stl_decompose(latency(step=0, seed=seed))
        result = cusum_changepoints(stl.resid, level=stl.deseasonalized, n_perm=199)
        flagged += bool(result.changepoints)
    assert flagged <= 1


def test_a_straight_trend_is_not_a_changepoint():
    rng = np.random.default_rng(4)
    result = cusum_changepoints(daily(np.linspace(0, 100, 200) + rng.normal(0, 3, 200)))
    assert result.changepoints == []
    assert result.p_value < 0.01  # the mean does move, but not as a step


def test_two_shifts_are_found_with_neighbouring_magnitudes():
    rng = np.random.default_rng(6)
    values = rng.normal(0, 1, 300)
    values[150:] += 30
    values[225:] += 8
    result = cusum_changepoints(daily(values))
    assert [(c.date - date(2025, 12, 1)).days for c in result.changepoints] == [150, 225]
    assert [c.magnitude for c in result.changepoints] == pytest.approx([30, 8], abs=0.5)


def test_cusum_is_seeded():
    series = latency(step=15)
    first, second = cusum_changepoints(series), cusum_changepoints(series)
    assert (first.p_value, first.changepoints) == (second.p_value, second.changepoints)


def test_cusum_edge_cases():
    flat = cusum_changepoints(daily([3.0] * 40))
    assert flat.changepoints == [] and flat.p_value == 1.0
    assert not flat.interpretation.details.assumptions[0].passed
    with pytest.raises(InsufficientDataError):
        cusum_changepoints(daily(np.arange(27.0)))
    with pytest.raises(ValueError, match="same dates"):
        cusum_changepoints(daily(np.arange(40.0)), level=daily(np.arange(41.0)))
    holed = daily([0.0] * 30 + [10.0] * 30)
    holed.iloc[5] = np.nan
    assert cusum_changepoints(holed).changepoints[0].date == date(2025, 12, 31)


# --- Forecast -------------------------------------------------------------------------------


def test_forecast_repeats_the_weekly_pattern():
    rng = np.random.default_rng(9)
    values = 100 + np.resize(WEEK, 140) + rng.normal(0, 2, 140)
    result = forecast(daily(values), horizon=14)
    assert [p.mean for p in result.points] == pytest.approx(100 + np.resize(WEEK, 14), abs=2)
    assert result.model.endswith("A)")
    first = date(2025, 12, 1) + timedelta(days=140)
    assert [p.date for p in result.points] == [first + timedelta(days=i) for i in range(14)]
    for p in result.points:
        assert p.lo95 < p.lo80 < p.mean < p.hi80 < p.hi95
        assert (p.hi95 - p.lo95) / (p.hi80 - p.lo80) == pytest.approx(1.959964 / 1.281552, rel=1e-5)
    assert result.points[0].hi95 - result.points[0].mean == pytest.approx(
        1.96 * result.resid_sd, rel=0.1
    )
    assert forecast(daily(values), horizon=14).points == result.points


def test_forecast_follows_the_new_level_after_a_shift():
    result = forecast(latency(), horizon=7)
    assert np.mean([p.mean for p in result.points]) == pytest.approx(990, abs=20)


def test_forecast_weekly_data_keeps_weekly_dates():
    series = daily(np.linspace(10, 30, 40), start="2026-01-05", freq="7D")
    result = forecast(series, horizon=3, period=4)
    assert [p.date for p in result.points] == [
        date(2026, 10, 12), date(2026, 10, 19), date(2026, 10, 26),
    ]  # fmt: skip
    assert result.points[0].mean == pytest.approx(30 + 20 / 39, abs=0.2)


def test_forecast_edge_cases():
    flat = forecast(daily([4.0] * 30), horizon=2)
    assert [(p.mean, p.lo95, p.hi95) for p in flat.points] == [(4, 4, 4)] * 2
    assert flat.model == "constant" and flat.resid_sd == 0
    short = forecast(daily([1.0, 3, 2, 4, 3, 5, 4, 6, 5, 7]), horizon=2)
    assert short.model.endswith("N)")  # too short for seasonality
    with pytest.raises(InsufficientDataError):
        forecast(daily(np.arange(9.0)))
    with pytest.raises(ValueError, match="horizon"):
        forecast(daily(np.arange(30.0)), horizon=0)


# --- Verdicts must match the numbers --------------------------------------------------------


def headline(result) -> str:
    return result.interpretation.executive.headline


def checks(result) -> dict[str, bool]:
    return {a.name: a.passed for a in result.interpretation.details.assumptions}


def test_rejected_trend_is_not_called_normal_variation():
    rng = np.random.default_rng(0)
    values = 100 + 0.3 * np.arange(365) + rng.normal(0, 10, 365)
    values[250:] += 60
    result = cusum_changepoints(daily(values))
    assert result.changepoints == [] and result.p_value <= 0.01
    assert headline(result) == "The level moves, but not as one clean step"
    assert checks(result)["Weak autocorrelation"] is False


def test_shift_inside_the_edge_margin_is_not_misdated():
    values = np.random.default_rng(2).normal(100, 5, 200)
    values[-7:] += 60
    result = cusum_changepoints(daily(values))
    assert result.changepoints == []
    assert "near the edge" in headline(result)
    assert result.peak_date == daily(values).index[193]


def test_quiet_series_wording():
    result = cusum_changepoints(daily(np.random.default_rng(5).normal(100, 5, 200)))
    assert headline(result) == "No level shift detected in the series supplied"
    assert checks(result)["Weak autocorrelation"] is True


def test_random_walk_shifts_are_marked_tentative():
    walk = np.cumsum(np.random.default_rng(3).normal(0, 1, 365))
    result = cusum_changepoints(daily(walk))
    assert checks(result)["Weak autocorrelation"] is False
    if result.changepoints:
        assert "tentative" in result.interpretation.executive.action


def test_stl_does_not_report_seasonality_in_white_noise():
    flagged = 0
    for seed in range(100):
        noise = np.random.default_rng(seed).normal(100, 10, 84)
        result = stl_decompose(daily(noise))
        flagged += "has a" in headline(result)
    assert flagged <= 5
    assert "Too few cycles" in headline(stl_decompose(daily(np.arange(14.0) % 5)))
    assert "strong repeating" in headline(stl_decompose(daily(100 + np.resize(WEEK, 70))))
    assert "repeating" in headline(stl_decompose(latency()))
    assert "has a" in headline(stl_decompose(latency()))


def test_short_series_forecasts_are_flagged():
    values = np.random.default_rng(6).normal(10, 1, 20)
    assert checks(forecast(daily(values)))["At least 30 periods"] is False
    with pytest.raises(ValueError):
        cusum_changepoints(daily(values), min_segment=5, max_changepoints=0)


@pytest.mark.parametrize(("days", "height"), [(10, 2500.0), (7, 3000.0)])
def test_a_spike_at_the_edge_does_not_hide_an_interior_shift(days, height):
    series = latency()
    series.iloc[:days] += height
    result = cusum_changepoints(series)
    (change,) = result.changepoints
    assert abs((change.date - series.index[STEP_AT].date()).days) <= 2
    assert change.magnitude == pytest.approx(170, abs=15)


def test_a_clear_edge_break_is_mentioned_beside_the_interior_shift():
    series = latency()
    series.iloc[:10] += 2500
    assert "possible further break" in cusum_changepoints(series).interpretation.executive.takeaway


# --- Combined analysis ----------------------------------------------------------------------


def test_analyze_timeseries_builds_the_whole_response():
    series = latency()
    result = analyze_timeseries(series, "D", 30)
    (change,) = result.changepoints
    assert abs((change.date - series.index[STEP_AT].date()).days) <= 2
    assert change.magnitude == pytest.approx(170, abs=10)
    assert (len(result.stl), len(result.forecast)) == (365, 30)
    assert change.date.isoformat() in result.interpretation.executive.headline
    assert "forecast is" in result.interpretation.executive.takeaway
    names = [a.name for a in result.interpretation.details.assumptions]
    assert len(names) == len(set(names)) and "Optimizer converged" in names
    TimeseriesResponse(
        stl=result.stl,
        changepoints=result.changepoints,
        forecast=result.forecast,
        interpretation=result.interpretation,
        sql=[],
    ).model_dump_json()


def test_analyze_timeseries_degrades_on_short_series():
    short = analyze_timeseries(daily(np.random.default_rng(7).normal(10, 1, 20)), horizon=5)
    assert short.changepoints == [] and len(short.forecast) == 5
    assert "Too short" in short.interpretation.executive.headline
    weekly = analyze_timeseries(
        daily(np.arange(9.0) + np.resize([0, 1, 0, -1], 9), start="2026-01-05", freq="7D"), "W"
    )
    assert weekly.forecast == [] and len(weekly.stl) == 9
    with pytest.raises(InsufficientDataError):
        analyze_timeseries(daily(np.arange(13.0)))


def test_analyze_timeseries_weekly_settings():
    rng = np.random.default_rng(8)
    values = rng.normal(100, 3, 52)
    values[30:] += 40
    result = analyze_timeseries(daily(values, start="2025-12-01", freq="7D"), "W", 4)
    (change,) = result.changepoints
    assert change.date == date(2025, 12, 1) + timedelta(weeks=30)
    assert "ETS(A,N,N)" in result.interpretation.details.test or "ETS(A,Ad,N)" in (
        result.interpretation.details.test
    )
    with pytest.raises(ValueError, match="apart"):
        analyze_timeseries(daily(values), "W")
    with pytest.raises(ValueError, match="freq"):
        analyze_timeseries(daily(values), "M")


def test_horizon_is_validated_even_when_too_short_to_forecast():
    series = daily(np.arange(9.0), freq="7D")
    assert analyze_timeseries(series, "W").forecast == []
    with pytest.raises(ValueError, match="horizon"):
        analyze_timeseries(series, "W", horizon=0)


def test_forecast_spread_does_not_overwrite_the_stl_residual_spread():
    series = latency()
    statistics = analyze_timeseries(series).interpretation.details.statistics
    stl = stl_decompose(series).interpretation.details.statistics
    ahead = forecast(series).resid_sd
    assert statistics["resid_sd"] == pytest.approx(stl["resid_sd"])
    assert statistics["forecast_resid_sd"] == pytest.approx(ahead)
    assert statistics["resid_sd"] != pytest.approx(ahead, rel=1e-3)


def test_changepoint_search_stops_splitting_at_the_limit(monkeypatch):
    calls = []
    original = timeseries._test_split

    def counted(values, *args):
        calls.append(values.size)
        return original(values, *args)

    monkeypatch.setattr(timeseries, "_test_split", counted)
    rng = np.random.default_rng(9)
    steps = np.repeat([0.0, 100.0, 300.0], [60, 60, 120]) + rng.normal(0, 5, 240)
    result = cusum_changepoints(daily(steps), max_changepoints=1, n_perm=199)
    assert len(result.changepoints) == 1
    assert calls == [240]


def test_a_block_as_long_as_the_series_is_rejected():
    with pytest.raises(ValueError, match="block_length"):
        cusum_changepoints(daily(np.arange(40.0)), block_length=40)


@pytest.mark.parametrize(("step", "seed"), [(170.0, 2), (123.0, 5), (250.0, 8), (0.0, 13)])
def test_stl_and_cusum_dating_follow_the_data_spec_reading_of_t6(step, seed):
    """DATA_SPEC T6: STL(period=7, robust=False), seasonal window 7; CUSUM on its residuals dates
    the new level from the day after |S_t| peaks."""
    series = latency(step, seed)
    reference = STL(series.to_numpy(), period=7, seasonal=7, robust=False).fit()
    path = np.cumsum(reference.resid - reference.resid.mean())
    expected = series.index[int(np.argmax(np.abs(path))) + 1]
    stl = stl_decompose(series)
    assert (stl.period, stl.seasonal_window, stl.robust) == (7, 7, False)
    assert stl.resid.to_numpy() == pytest.approx(reference.resid, abs=1e-9)
    assert cusum_changepoints(stl.resid).peak_date == expected
    if step:
        assert abs((expected - series.index[STEP_AT]).days) <= 7
        # `analyze_timeseries` dates on observed - seasonal, which may differ by a few days.
        (shift,) = analyze_timeseries(series).changepoints
        assert abs((shift.date - series.index[STEP_AT].date()).days) <= 7
