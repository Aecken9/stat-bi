"""Changepoint dating: accepted CUSUM shifts are re-dated by least squares (BOARD.md CCR #8)."""

from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest

from app.services import timeseries
from app.services.timeseries import analyze_timeseries, cusum_changepoints, stl_decompose

START = date(2025, 12, 1)
WEEK = np.array([-20.0, -10, 0, 5, 10, 20, -5])


def steps(seed: int, n: int, *shifts: tuple[int, float]) -> pd.Series:
    """Daily values around 820 with a weekly pattern, noise of sd 30 and level steps."""
    values = 820 + np.resize(WEEK, n) + np.random.default_rng(seed).normal(0, 30, n)
    for at, height in shifts:
        values[at:] += height
    return pd.Series(values, index=pd.date_range(START, periods=n))


def days(changepoints) -> list[int]:
    return [(c.date - START).days for c in changepoints]


def cusum_only(monkeypatch, series: pd.Series):
    """The analysis as it was before re-dating: the accepted CUSUM splits themselves."""
    with monkeypatch.context() as patch:
        patch.setattr(timeseries, "_redate", lambda values, splits, *args: list(splits))
        return analyze_timeseries(series, "D", 1).changepoints


def least_squares_split(values: np.ndarray, margin: int = 3) -> int:
    """Brute force over every split: the one leaving the least squared error around two means."""

    def error(k: int) -> float:
        return sum(float(np.sum((part - part.mean()) ** 2)) for part in (values[:k], values[k:]))

    return min(range(margin, values.size - margin + 1), key=error)


@pytest.mark.parametrize(
    ("seed", "n", "at", "height", "cusum_day", "magnitude"),
    [
        (11, 200, 16, 170, 29, 164.12),  # start of the range
        (2, 200, 100, 170, 100, 169.79),  # middle: already right, and left alone
        (24, 200, 180, 170, 172, 169.19),  # 20 days before the end
        (7, 200, 191, 170, 186, 193.37),  # 9 days before the end, inside the minimum segment
    ],
)
def test_a_single_step_is_dated_exactly(monkeypatch, seed, n, at, height, cusum_day, magnitude):
    series = steps(seed, n, (at, height))
    assert days(cusum_only(monkeypatch, series)) == [cusum_day]
    (change,) = analyze_timeseries(series, "D", 1).changepoints
    assert change.date == START + timedelta(days=at)
    assert change.magnitude == pytest.approx(magnitude, abs=0.01)
    level = stl_decompose(series).deseasonalized.to_numpy()
    assert least_squares_split(level) == at
    assert change.magnitude == pytest.approx(level[at:].mean() - level[:at].mean())


def test_two_steps_are_each_dated_between_their_neighbours(monkeypatch):
    series = steps(8, 220, (80, 120), (200, 70))
    assert days(cusum_only(monkeypatch, series)) == [80, 189]
    found = analyze_timeseries(series, "D", 1).changepoints
    assert days(found) == [80, 200]
    assert [c.magnitude for c in found] == pytest.approx([121.18, 65.36], abs=0.01)
    level = stl_decompose(series).deseasonalized.to_numpy()
    assert least_squares_split(level[:200]) == 80
    assert 80 + least_squares_split(level[80:]) == 200


def test_a_fall_after_a_rise_keeps_both_directions():
    found = analyze_timeseries(steps(1, 220, (80, 150), (196, -90)), "D", 1).changepoints
    assert days(found) == [80, 196]
    assert [c.magnitude for c in found] == pytest.approx([149.00, -88.24], abs=0.01)


@pytest.mark.parametrize("seed", [0, 1, 2, 5])
def test_noise_without_a_step_has_no_changepoint(seed):
    assert analyze_timeseries(steps(seed, 200), "D", 1).changepoints == []


@pytest.mark.parametrize(
    "series",
    [
        steps(11, 200, (16, 170)),
        steps(24, 200, (180, 170)),
        steps(8, 220, (80, 120), (200, 70)),
        steps(0, 200),
    ],
    ids=["start", "end", "two", "none"],
)
def test_dating_changes_neither_detection_nor_p_values(monkeypatch, series):
    before = cusum_only(monkeypatch, series)
    after = analyze_timeseries(series, "D", 1).changepoints
    assert [c.p_value for c in after] == [c.p_value for c in before]


def test_redating_leaves_a_margin_at_the_ends():
    values = np.r_[np.zeros(59), 10.0]  # the step is one period before the end
    assert timeseries._redate(values, [40], 0, 60, 3) == [57]
    assert timeseries._redate(values[::-1], [20], 0, 60, 3) == [3]


def test_redating_only_takes_splits_in_the_detected_direction():
    # The split at 30 steps up. The fall at 55 fits better still, but the rise at 20 is taken.
    values = np.r_[np.zeros(20), np.full(35, 10.0), np.full(5, -8.0)]
    assert least_squares_split(values) == 55
    assert timeseries._redate(values, [30], 0, 60, 3) == [20]
    # With no split in that direction the date stays.
    assert timeseries._redate(np.r_[np.full(30, 5.0), np.zeros(30)], [30], 0, 60, 3) == [30]
    falling = np.linspace(10, 0, 60)
    assert timeseries._redate(falling, [30], 0, 60, 3) == [30]


def test_redating_stays_inside_the_stretch_left_after_edge_cuts():
    values = np.r_[np.full(10, 100.0), np.zeros(30), np.full(30, 5.0)]
    assert timeseries._redate(values, [50], 10, 70, 3) == [40]


def test_each_p_value_stays_with_its_shift(monkeypatch):
    series = steps(8, 220, (80, 120), (200, 70))
    before = cusum_only(monkeypatch, series)
    after = analyze_timeseries(series, "D", 1).changepoints
    assert before[0].p_value != before[1].p_value
    assert [c.p_value for c in after] == [c.p_value for c in before]


def test_the_headline_names_the_final_date():
    result = cusum_changepoints(steps(24, 200, (180, 170)))
    (change,) = result.changepoints
    assert change.date == START + timedelta(days=180)
    assert change.date.isoformat() in result.interpretation.executive.headline
    assert "dated by least squares" in result.interpretation.details.notes


# --- NovaCart ------------------------------------------------------------------------------


def novacart_mobile(conn, start: str, end: str) -> pd.Series:
    frame = conn.execute(
        "SELECT date, AVG(checkout_latency_ms) AS value FROM vw_sessions "
        "WHERE device = 'mobile' AND date BETWEEN CAST(? AS DATE) AND CAST(? AS DATE) "
        "GROUP BY date ORDER BY date",
        [start, end],
    ).df()
    return pd.Series(frame["value"].to_numpy(dtype=float), index=pd.DatetimeIndex(frame["date"]))


@pytest.mark.parametrize(
    ("start", "end", "cusum_date", "magnitude"),
    [
        ("2025-12-01", "2026-08-18", date(2026, 8, 1), 165.99),
        ("2025-12-01", "2026-08-21", date(2026, 8, 1), 164.03),
        ("2025-12-01", "2026-08-22", date(2026, 8, 8), 162.37),
        ("2025-12-01", "2026-08-31", date(2026, 8, 12), 169.14),
        ("2025-12-01", "2026-11-30", date(2026, 8, 12), 170.44),
        ("2026-07-15", "2026-11-30", date(2026, 8, 13), 168.82),
    ],
)
def test_novacart_mobile_step_is_dated_exactly(
    novacart, monkeypatch, start, end, cusum_date, magnitude
):
    series = novacart_mobile(novacart, start, end)
    assert [c.date for c in cusum_only(monkeypatch, series)] == [cusum_date]
    (change,) = analyze_timeseries(series, "D", 1).changepoints
    assert change.date == date(2026, 8, 12)
    assert change.magnitude == pytest.approx(magnitude, abs=0.01)
    assert change.p_value <= 0.01


def test_novacart_step_is_not_claimed_five_days_after_it(novacart):
    series = novacart_mobile(novacart, "2025-12-01", "2026-08-16")
    assert analyze_timeseries(series, "D", 1).changepoints == []
