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
    backtest_forecast,
    cusum_changepoints,
    detect_variance_change,
    fit_level_shift,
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
    result = cusum_changepoints(daily(values))
    assert result.changepoints == [] and result.p_value <= 0.01
    assert headline(result) == "The level moves, but not as one clean step"
    assert checks(result)["Weak autocorrelation"] is False


def test_step_riding_on_a_trend_is_dated_and_sized_net_of_the_slope():
    rng = np.random.default_rng(0)
    values = 100 + 0.3 * np.arange(365) + rng.normal(0, 10, 365)
    values[250:] += 60
    result = cusum_changepoints(daily(values))
    (shift,) = result.changepoints
    assert shift.date == daily(values).index[250].date()
    assert shift.magnitude == pytest.approx(60.35, abs=0.01)  # the two means differ by 115
    assert (
        "the p-value is for a change in level overall" in result.interpretation.executive.takeaway
    )
    assert "line-plus-step fit" in result.interpretation.details.notes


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
    analysis = analyze_timeseries(series)
    statistics = analysis.interpretation.details.statistics
    post_break = series[series.index >= pd.Timestamp(analysis.changepoints[-1].date)]
    ahead = forecast(post_break).resid_sd
    clean_resid_sd = float(np.std([p.resid for p in analysis.stl], ddof=1))
    assert statistics["resid_sd"] == pytest.approx(clean_resid_sd)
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


# --- Wave 5 additions: level shift, moving-block bootstrap, variance change, backtest -------


def test_level_shift_intervention_removes_backward_stl_smearing():
    """Removing the step before STL keeps the pre-break trend flat and preserves additivity."""
    import math

    from statsmodels.regression.linear_model import OLS

    series = latency(step=170.0, seed=2)
    raw_stl = stl_decompose(series)
    analysis = analyze_timeseries(series, "D", 30, unit="ms", metric="checkout_latency_ms")

    assert analysis.level_shift is not None
    ls = analysis.level_shift
    assert ls.removed_from_stl is True
    assert ls.date == analysis.changepoints[0].date

    # Independently verify OLS (seasonal dummies + centred trend + step) with Newey-West HAC.
    y = series.to_numpy(dtype=float)
    n = y.size
    t = np.arange(n, dtype=float)
    idx = [p.date for p in analysis.stl].index(ls.date)
    design = np.column_stack(
        [np.ones(n)]
        + [(t % 7 == phase).astype(float) for phase in range(1, 7)]
        + [(t - t.mean()) / (n - 1), (t >= idx).astype(float)]
    )
    maxlags = max(1, int(math.floor(4.0 * (n / 100.0) ** (2.0 / 9.0))))
    ref = OLS(y, design).fit(
        cov_type="HAC", cov_kwds={"maxlags": maxlags, "use_correction": True}, use_t=True
    )
    ref_ci = ref.conf_int(alpha=0.05)[-1]
    assert ls.size == pytest.approx(float(ref.params[-1]), rel=1e-9)
    assert ls.ci_low == pytest.approx(float(ref_ci[0]), rel=1e-9)
    assert ls.ci_high == pytest.approx(float(ref_ci[1]), rel=1e-9)
    assert ls.ci_low < ls.size < ls.ci_high

    # Additivity observed == trend + seasonal + resid holds identically for every day.
    for pt in analysis.stl:
        assert pt.trend + pt.seasonal + pt.resid == pytest.approx(pt.observed, abs=1e-9)

    # Raw STL smears upward before Aug 12; step-removed STL stays near the ~820 baseline.
    raw_pre_jump = raw_stl.trend.iloc[idx - 1] - raw_stl.trend.iloc[idx - 30]
    clean_pre_jump = analysis.stl[idx - 1].trend - analysis.stl[idx - 30].trend
    assert raw_pre_jump > 40.0  # raw STL leaks upward before the break
    assert abs(clean_pre_jump) < 20.0  # step-removed STL does not smear backward
    # Sharp jump right at the break date.
    assert analysis.stl[idx].trend - analysis.stl[idx - 1].trend == pytest.approx(ls.size, abs=20.0)


def test_fit_level_shift_zero_variance_edge_case():
    exact = daily([100.0] * 40 + [150.0] * 40)
    ls, step_vec = fit_level_shift(exact, [exact.index[40].date()], seasonal_period=7)
    assert ls.size == pytest.approx(50.0, abs=1e-9)
    assert ls.ci_low == pytest.approx(50.0, abs=1e-9)
    assert ls.ci_high == pytest.approx(50.0, abs=1e-9)
    assert np.allclose(step_vec[:40], 0.0) and np.allclose(step_vec[40:], 50.0)


def test_cusum_p_reports_honest_floor_and_matches_first_changepoint():
    series = latency(step=170.0, seed=2)
    analysis = analyze_timeseries(series, "D", 30, unit="ms", metric="checkout_latency_ms")
    assert analysis.cusum_p is not None
    assert analysis.cusum_p.resamples == 999
    assert analysis.cusum_p.floor_hit is True
    assert analysis.cusum_p.value == pytest.approx(0.001)
    assert analysis.cusum_p.block_length is not None and analysis.cusum_p.block_length >= 1
    assert analysis.changepoints[0].p_value == analysis.cusum_p.value
    assert "p < 0.001, 999 resamples" in analysis.interpretation.executive.takeaway
    assert "p = 0.001" not in analysis.interpretation.executive.takeaway


def test_few_blocks_caveat_on_short_persistent_series():
    """Orchestrator decision: when block bootstrap returns few_blocks (<8 blocks), flag caveat."""
    rng = np.random.default_rng(7)
    n = 90
    e = rng.normal(0, 1, n)
    x = np.empty(n)
    x[0] = e[0]
    for i in range(1, n):
        x[i] = 0.9 * x[i - 1] + e[i]
    # Large step with alpha=0.05 ensures the tentative branch under few_blocks is exercised.
    x[45:] += 20.0
    result = cusum_changepoints(daily(x), alpha=0.05, n_perm=199, seed=7)
    assert result.few_blocks is True
    assert result.cusum_p is not None and result.cusum_p.block_length is not None
    assert n / result.cusum_p.block_length < 8
    by_name = {a.name: a for a in result.interpretation.details.assumptions}
    assert by_name["Enough bootstrap blocks"].passed is False
    assert "13-16%" in by_name["Enough bootstrap blocks"].note
    assert result.changepoints
    assert "tentative" in result.interpretation.executive.headline.lower()
    assert "13-16%" in result.interpretation.executive.action


def test_variance_change_detects_volatility_jump_and_stays_quiet_on_constant_spread():
    rng = np.random.default_rng(12)
    homoskedastic = daily(rng.normal(0, 10, 300))
    quiet = detect_variance_change(homoskedastic, n_resamples=199, seed=12)
    assert quiet is not None
    assert quiet.detected is False
    assert quiet.date is None
    assert quiet.p_value is not None and quiet.p_value > 0.01

    shifted = daily(np.r_[rng.normal(0, 10, 150), rng.normal(0, 25, 150)])
    found = detect_variance_change(shifted, n_resamples=199, seed=12)
    assert found is not None
    assert found.detected is True
    assert found.date is not None
    assert abs((found.date - date(2025, 12, 1) - timedelta(days=150)).days) <= 10
    assert found.ratio is not None and found.ratio == pytest.approx(2.5, abs=0.5)
    assert found.p_value is not None and found.p_value <= 0.01

    # Zero-variance residuals never divide by zero.
    flat = detect_variance_change(daily([0.0] * 60))
    assert flat is not None and flat.detected is False and flat.ratio is None


def test_post_break_forecast_backtest_and_caveats():
    series = latency(step=170.0, seed=2)
    analysis = analyze_timeseries(series, "D", 30, unit="ms", metric="checkout_latency_ms")
    assert analysis.forecast_fit_from == analysis.changepoints[-1].date
    assert analysis.backtest is not None
    assert analysis.backtest.windows == 6
    assert analysis.backtest.horizon == 30
    assert analysis.backtest.coverage_80 == pytest.approx(0.8222, abs=0.01)
    assert analysis.backtest.coverage_95 == pytest.approx(0.9722, abs=0.01)
    assert any("no annual or holiday seasonality" in c for c in analysis.forecast_caveats)
    assert any("Black Friday" in c or "December" in c for c in analysis.forecast_caveats)
    assert any(analysis.forecast_fit_from.isoformat() in c for c in analysis.forecast_caveats)
    assert analysis.interpretation.evidence_level == "descriptive"

    # Constant series returns None for backtest (no uncertainty).
    assert backtest_forecast(daily([5.0] * 60), horizon=7) is None


def test_metric_tailored_recommendations_avoid_pricing_for_latency():
    series = latency(step=170.0, seed=2)
    lat = analyze_timeseries(series, "D", 14, unit="ms", metric="checkout_latency_ms")
    assert "pricing" not in lat.interpretation.executive.action.lower()
    assert "deploy" in lat.interpretation.executive.action.lower()

    rev = analyze_timeseries(series, "D", 14, unit="usd", metric="revenue")
    assert "traffic" in rev.interpretation.executive.action.lower()

    generic = analyze_timeseries(series, "D", 14)
    assert "pricing" not in generic.interpretation.executive.action.lower()


# --- L-STATS-FIX2: a trend with no break must not read as a level shift --------------------------


def _drift_series(rng: np.random.Generator, *, trend_sd: float = 0.0, step_sd: float = 0.0):
    """180 days: weekly pattern + unit noise, optionally a total drift or a step at day 100."""
    days = np.arange(180)
    values = 100 + np.tile([3.0, 1, 0, -1, -2, 0, 2], 26)[:180] + rng.normal(0, 1, 180)
    values += trend_sd * days / 180 + step_sd * (days >= 100)
    return pd.Series(values, index=pd.date_range("2026-01-01", periods=180, freq="D"))


def _stl_shift_dates(series: pd.Series) -> list[date]:
    stl = timeseries.stl_decompose(series, 7)
    result = timeseries.cusum_changepoints(
        stl.resid, level=stl.deseasonalized, block_length=7, min_segment=14, n_perm=199
    )
    return [c.date for c in result.changepoints]


def test_trend_false_alarms_stay_under_six_percent_and_steps_are_still_found():
    rng = np.random.default_rng(timeseries.SEED)
    alarms = sum(bool(_stl_shift_dates(_drift_series(rng, trend_sd=2.0))) for _ in range(300))
    assert alarms == 9
    assert alarms / 300 <= 0.06  # without the margin: about 15%
    truth = date(2026, 4, 11)
    found = sum(
        any(abs((d - truth).days) <= 7 for d in _stl_shift_dates(_drift_series(rng, step_sd=1.5)))
        for _ in range(100)
    )
    assert found == 97
    assert found >= 90


# --- L-STATS-FIX3: line plus step is tested against the line (nested) ----------------------------


def _found_near_break(rng, **kwargs) -> bool:
    return any(
        abs((d - date(2026, 4, 11)).days) <= 7
        for d in _stl_shift_dates(_drift_series(rng, **kwargs))
    )


@pytest.mark.parametrize(
    ("step_sd", "trend_sd", "expected", "floor"),
    [(1.5, 2.0, 89, 70), (3.0, 4.0, 100, 87)],  # step alone against line: 59 and 79
)
def test_a_step_riding_on_a_trend_is_detected(step_sd, trend_sd, expected, floor):
    rng = np.random.default_rng(timeseries.SEED)
    found = sum(_found_near_break(rng, step_sd=step_sd, trend_sd=trend_sd) for _ in range(100))
    assert found == expected
    assert found >= floor


def test_a_curved_trend_with_no_break_is_rarely_called_a_step():
    """A line plus a step also fits a bend better than a line does; the quadratic guard stops it."""
    rng = np.random.default_rng(timeseries.SEED)
    x = np.arange(180) / 180
    alarms = sum(bool(_stl_shift_dates(_drift_series(rng) + 4 * x**2)) for _ in range(200))
    assert alarms == 11
    assert alarms / 200 <= 0.08  # without the guard: about 77%


def test_steps_on_a_trend_are_sized_together_with_one_slope():
    t = np.arange(180)
    values = 0.05 * t + 4.0 * (t >= 60) + 3.0 * (t >= 120)
    heights = timeseries._steps_on_a_common_slope(values, [60, 120])
    assert heights == pytest.approx([4.0, 3.0])


@pytest.mark.parametrize(("n", "margin"), [(12, 6), (53, 6), (180, 14)])
def test_trend_step_matches_a_brute_force_least_squares_search(n, margin):
    rng = np.random.default_rng(timeseries.SEED)
    t = np.arange(n)
    values = 0.1 * t + 2.0 * (t >= n // 2) + rng.normal(0, 1, n)
    fits = {}
    for k in range(margin, n - margin + 1):
        design = np.column_stack([np.ones(n), t, t >= k]).astype(float)
        coef = np.linalg.lstsq(design, values, rcond=None)[0]
        fits[k] = (float(np.sum((values - design @ coef) ** 2)), float(coef[2]))
    split = min(fits, key=lambda k: fits[k][0])
    fit = timeseries._trend_step(values, margin)
    assert fit.split == split
    assert fit.size == pytest.approx(fits[split][1])


def test_the_studio_takeaway_does_not_call_a_step_on_a_trend_a_raw_mean_shift():
    rng = np.random.default_rng(0)
    values = 100 + 0.3 * np.arange(365) + rng.normal(0, 10, 365)
    values[250:] += 60
    analysis = analyze_timeseries(daily(values), "D", 14)
    takeaway = analysis.interpretation.executive.takeaway
    assert analysis.changepoints[0].magnitude == pytest.approx(60.0, abs=0.5)
    assert "raw deseasonalized mean shift" not in takeaway
    assert "not for the step alone" in takeaway

    flat = 100 + rng.normal(0, 10, 365)
    flat[250:] += 60
    takeaway = analyze_timeseries(daily(flat), "D", 14).interpretation.executive.takeaway
    assert "raw deseasonalized mean shift" in takeaway
