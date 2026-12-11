"""Event Impact DiD engine (services/did.py) against known truths and a simulated null.

The design is pinned in API.md Wave 6 pin 3: weekly treated-minus-control gaps over relative-week
bins, ATT = mean(post gaps) - mean(pre gaps) with Welch SE and t(G - 1), leads/lags against
rel_period -1 with SE s_gap * sqrt(2) and t(G - 2), and a slope t-test on the pre gaps. With
fewer than 12 bins the interval, p-value and TOST use Welch-Satterthwaite df (W7a).
"""

import datetime as dt
import math

import numpy as np
import pandas as pd
import pytest
from scipy import stats
from scipy.signal import lfilter

from app.schemas import EventImpactResponse
from app.services import SEED, InsufficientDataError, did

EVENT = dt.date(2026, 3, 4)  # a Wednesday: bins are not calendar weeks
SPAN = (dt.date(2025, 1, 1), dt.date(2027, 12, 31))
SPEC = did.MetricSpec("latency", "latency", "ms", "mean", 25.0)


def panel(
    rng: np.random.Generator,
    *,
    step: float = 0.0,
    pre_slope: float = 0.0,
    pre_weeks: int = 8,
    post_weeks: int = 8,
    per_day: int = 10,
    week_sd: float = 2.0,
    noise_sd: float = 20.0,
) -> pd.DataFrame:
    """Daily `date, arm, n, total` rows: both arms share a trend and a weekly shock.

    The treated arm gets `step` from the event on and drifts `pre_slope` per week before it
    (reaching 0 in week -1).
    """
    rows = []
    days = range(-7 * pre_weeks, 7 * post_weeks)
    weeks = {w: rng.normal(0, week_sd, 3) for w in range(-pre_weeks, post_weeks)}
    for d in days:
        w = d // 7
        common, shock_t, shock_c = weeks[w]
        base = 500 + 0.3 * d + common
        effect = step if d >= 0 else pre_slope * (w + 1)
        for arm, level in (("treated", base + 300 + effect + shock_t), ("control", base + shock_c)):
            values = level + rng.normal(0, noise_sd, per_day)
            rows.append(
                {
                    "date": EVENT + dt.timedelta(days=d),
                    "arm": arm,
                    "n": per_day,
                    "total": float(values.sum()),
                }
            )
    return pd.DataFrame(rows)


def cells_of(daily: pd.DataFrame, pre_weeks: int = 8, post_weeks: int = 8) -> pd.DataFrame:
    return did.weekly_cells(daily, EVENT, pre_weeks, post_weeks, kind="mean", span=SPAN)


def response(est: did.DidEstimate, cells: pd.DataFrame, pre: int = 8, post: int = 8) -> dict:
    payload = did.build_response(
        est, cells, SPEC, event_date=EVENT, segment_by="device", treated="mobile",
        control="desktop", pre_weeks=pre, post_weeks=post, freq="W", dollar=None,
        extra_assumptions=[], daily=None, sql=[],
    )  # fmt: skip
    return EventImpactResponse.model_validate(payload).model_dump()


def by_name(payload: dict) -> dict[str, dict]:
    return {a["name"]: a for a in payload["interpretation"]["details"]["assumptions"]}


# --- Bins -----------------------------------------------------------------------------------


def test_relative_period_floors_toward_negative_infinity():
    dates = [EVENT + dt.timedelta(days=d) for d in (-8, -7, -1, 0, 6, 7)]
    assert did.relative_period(dates, EVENT).tolist() == [-2, -1, -1, 0, 0, 1]


def test_window_bounds_cover_whole_relative_weeks():
    assert did.window_bounds(EVENT, 8, 8) == (EVENT - dt.timedelta(56), EVENT + dt.timedelta(55))


def test_weekly_cells_pool_rows_and_count_missing_days_as_zero_for_flows():
    daily = pd.DataFrame(
        [
            {"date": EVENT, "arm": "treated", "n": 2, "total": 10.0},
            {"date": EVENT + dt.timedelta(1), "arm": "treated", "n": 3, "total": 30.0},
            {"date": EVENT, "arm": "control", "n": 5, "total": 5.0},
        ]
    )
    means = did.weekly_cells(daily, EVENT, 1, 1, kind="mean", span=SPAN)
    row = means.set_index("rel_period").loc[0]
    assert row.treated_value == pytest.approx(40 / 5) and row.control_value == pytest.approx(1)
    assert (row.treated_n, row.control_n, row.days) == (5, 5, 7)
    flows = did.weekly_cells(daily, EVENT, 1, 1, kind="per_day", span=SPAN, scale=2.0)
    row = flows.set_index("rel_period").loc[0]
    assert row.treated_value == pytest.approx(2 * 40 / 7)
    # Clipped to the data: only 3 days of week 0 exist.
    short = did.weekly_cells(
        daily, EVENT, 1, 1, kind="per_day", span=(SPAN[0], EVENT + dt.timedelta(2))
    )
    assert short.set_index("rel_period").loc[0].treated_value == pytest.approx(40 / 3)


def test_a_bin_missing_one_arm_counts_zero_for_flows_and_drops_for_means():
    daily = pd.DataFrame(
        [
            {"date": EVENT - dt.timedelta(1), "arm": "treated", "n": 2, "total": 14.0},
            {"date": EVENT, "arm": "treated", "n": 2, "total": 14.0},
            {"date": EVENT, "arm": "control", "n": 1, "total": 7.0},
        ]
    )
    flows = did.weekly_cells(daily, EVENT, 2, 1, kind="per_day", span=SPAN)
    assert flows["rel_period"].tolist() == [-2, -1, 0]  # week -2 has no rows: zero, kept
    week = flows.set_index("rel_period").loc[-1]
    assert (week.treated_value, week.control_value) == (pytest.approx(2.0), 0.0)
    assert (week.treated_n, week.control_n) == (2, 0)
    means = did.weekly_cells(daily, EVENT, 2, 1, kind="mean", span=SPAN)
    assert means["rel_period"].tolist() == [0]
    points = did.daily_points(daily, EVENT, 1, 1, kind="mean", span=SPAN)
    assert [p["rel_period"] for p in points] == [0]
    points = did.daily_points(daily, EVENT, 1, 1, kind="per_day", span=SPAN)
    assert len(points) == 14 and points[6]["control_value"] == 0.0


# --- Known truths ---------------------------------------------------------------------------


def test_matches_the_pinned_formulas_by_hand():
    rng = np.random.default_rng(SEED)
    cells = cells_of(panel(rng, step=50))
    est = did.estimate_did(cells, alpha=0.05)
    gap = (cells["treated_value"] - cells["control_value"]).to_numpy()
    rel = cells["rel_period"].to_numpy()
    pre, post = gap[rel < 0], gap[rel >= 0]
    welch_se = math.sqrt(pre.var(ddof=1) / 8 + post.var(ddof=1) / 8)
    # AR(1) widening, recomputed from its definition: rho = max(0, r1 + 1.5 / G).
    e = np.r_[pre - pre.mean(), post - post.mean()]
    rho = max(0.0, float((e[:-1] * e[1:]).sum() / (e @ e)) + 1.5 / 16)
    corr = rho ** np.abs(np.subtract.outer(np.arange(16), np.arange(16)))
    w = np.r_[-np.ones(8), np.ones(8)] / 8
    m = np.eye(16) - np.kron(np.eye(2), np.full((8, 8), 1 / 8))
    factor = math.sqrt((w @ corr @ w) / np.trace(m @ corr) / ((w @ w) / 14))
    se = welch_se * factor
    assert (est.serial_rho, est.serial_factor) == pytest.approx((rho, factor))
    assert est.att == pytest.approx(post.mean() - pre.mean())
    assert est.se == pytest.approx(se)
    q = stats.t.isf(0.025, 15)
    assert (est.ci_low, est.ci_high) == pytest.approx((est.att - q * se, est.att + q * se))
    assert est.p_value == pytest.approx(2 * stats.t.sf(abs(est.att / se), 15))
    assert (est.n_clusters, est.df) == (16, 15)
    s_gap = math.sqrt((((pre - pre.mean()) ** 2).sum() + ((post - post.mean()) ** 2).sum()) / 14)
    assert est.s_gap == pytest.approx(s_gap)
    ref = gap[rel == -1][0]
    q_w = stats.t.isf(0.025, 14)
    for point in est.event_study:
        if point.rel_period == -1:
            assert point.is_reference and point.estimate == 0.0 and point.ci_low is None
            continue
        expected = gap[rel == point.rel_period][0] - ref
        assert point.estimate == pytest.approx(expected)
        assert point.ci_high - point.ci_low == pytest.approx(2 * q_w * s_gap * math.sqrt(2))
    fit = stats.linregress(rel[rel < 0], pre)
    assert est.pre_trend.slope == pytest.approx(fit.slope)
    assert est.pre_trend.p_value == pytest.approx(fit.pvalue)
    assert est.pre_trend.df == 6
    # Equal-weight arm means: the 2x2 table reproduces the ATT exactly.
    assert est.treated_diff - est.control_diff == pytest.approx(est.att)


def test_planted_step_is_recovered_and_passes_the_pre_trend_check():
    rng = np.random.default_rng(SEED)
    cells = cells_of(panel(rng, step=50))
    est = did.estimate_did(cells)
    assert abs(est.att - 50) < 2 * est.se
    assert est.ci_low < 50 < est.ci_high
    assert est.pre_trend.passed is True
    payload = response(est, cells)
    assert payload["verdict"]["state"] == "clear_change"
    assert by_name(payload)["Parallel pre-trends"]["passed"] is True
    assert payload["interpretation"]["evidence_level"] == "quasi_experimental"
    assert payload["p_value"] > 0


def test_diverging_pre_trend_fails_the_check_and_the_assumption():
    rng = np.random.default_rng(SEED)
    cells = cells_of(panel(rng, step=50, pre_slope=5.0))
    est = did.estimate_did(cells)
    assert est.pre_trend.passed is False
    assert est.pre_trend.slope == pytest.approx(5.0, abs=1.5)
    payload = response(est, cells)
    assert payload["pre_trend"]["passed"] is False
    assert payload["pre_trend"]["test"] == "slope_t"
    assert by_name(payload)["Parallel pre-trends"]["passed"] is False
    assert "Caution" in payload["interpretation"]["executive"]["takeaway"]


def test_enough_clusters_keep_the_t_g_minus_1_interval():
    rng = np.random.default_rng(SEED)
    cells = cells_of(panel(rng, step=50, pre_weeks=6, post_weeks=6), 6, 6)
    est = did.estimate_did(cells)
    assert (est.n_clusters, est.df, est.few_clusters) == (12, 11, False)
    assert est.ci_high - est.att == pytest.approx(stats.t.isf(0.025, 11) * est.se)
    payload = response(est, cells, 6, 6)
    assert by_name(payload)["Enough clusters for relative-week inference"]["passed"] is True
    assert "Satterthwaite" not in payload["verdict"]["method"]
    assert "t(df = 11)" in payload["verdict"]["method"]
    notes = payload["interpretation"]["details"]["notes"]
    assert "df = 11, from the number of weekly clusters minus 1" in notes


def welch_df(pre: np.ndarray, post: np.ndarray) -> float:
    """The textbook Welch-Satterthwaite formula."""
    a, b = pre.var(ddof=1) / pre.size, post.var(ddof=1) / post.size
    return float((a + b) ** 2 / (a**2 / (pre.size - 1) + b**2 / (post.size - 1)))


@pytest.mark.parametrize(("pre_weeks", "post_weeks"), [(4, 5), (3, 6), (5, 6)])
def test_few_unbalanced_clusters_use_welch_satterthwaite_df(pre_weeks, post_weeks):
    rng = np.random.default_rng(SEED)
    panel_ = panel(rng, step=50, pre_weeks=pre_weeks, post_weeks=post_weeks)
    cells = cells_of(panel_, pre_weeks, post_weeks)
    est = did.estimate_did(cells)
    gap = (cells["treated_value"] - cells["control_value"]).to_numpy()
    post = cells["rel_period"].to_numpy() >= 0
    welch = stats.ttest_ind(gap[post], gap[~post], equal_var=False)  # an independent oracle
    low, high = welch.confidence_interval(0.95)
    assert est.few_clusters and est.df == pytest.approx(welch.df)
    assert est.df == pytest.approx(welch_df(gap[~post], gap[post]))
    assert est.df < est.n_clusters - 1  # so the interval is wider than t(G - 1)
    assert est.p_value == pytest.approx(welch.pvalue)
    assert (est.ci_low, est.ci_high) == pytest.approx((low, high))


@pytest.mark.parametrize("weeks", [3, 4, 5])
def test_few_balanced_clusters_use_the_pooled_df(weeks):
    rng = np.random.default_rng(SEED)
    cells = cells_of(panel(rng, step=50, pre_weeks=weeks, post_weeks=weeks), weeks, weeks)
    est = did.estimate_did(cells)
    gap = (cells["treated_value"] - cells["control_value"]).to_numpy()
    post = cells["rel_period"].to_numpy() >= 0
    pooled = stats.ttest_ind(gap[post], gap[~post], equal_var=True)  # an independent oracle
    low, high = pooled.confidence_interval(0.95)
    assert est.few_clusters and est.df == 2 * weeks - 2 and est.serial_factor == 1.0
    assert est.p_value == pytest.approx(pooled.pvalue)
    assert (est.ci_low, est.ci_high) == pytest.approx((low, high))
    method = response(est, cells, weeks, weeks)["verdict"]["method"]
    assert f"t(df = {2 * weeks - 2}, pooled G - 2)" in method


def _gap_cells(gaps: np.ndarray, n_pre: int) -> pd.DataFrame:
    rel = np.arange(gaps.size) - n_pre
    return pd.DataFrame(
        {"rel_period": rel, "period_start": rel, "treated_value": gaps, "control_value": 0.0}
    )


def _gap_rejections(n_pre: int, n_post: int, phi: float, reps: int) -> int:
    """Null rejections when a weekly gap is AR(1) shocks (variance 8) plus noise (200 / 7)."""
    rng = np.random.default_rng(SEED)
    g = n_pre + n_post
    rejected = 0
    for _ in range(reps):
        shocks = np.empty(g + 30)
        eps = rng.normal(0, 1, g + 30)
        shocks[0] = eps[0]
        for t in range(1, g + 30):
            shocks[t] = phi * shocks[t - 1] + math.sqrt(1 - phi**2) * eps[t]
        gaps = math.sqrt(8) * shocks[30:] + rng.normal(0, math.sqrt(200 / 7), g)
        rejected += did.estimate_did(_gap_cells(gaps, n_pre)).p_value < 0.05
    return rejected


def test_short_balanced_window_has_nominal_size():
    # 3 + 3 weeks: Welch-Satterthwaite df rejected 2.75-3.5%; the pooled df is exact.
    rejected = _gap_rejections(3, 3, 0.0, 4000)
    assert rejected == 194
    assert 0.045 <= rejected / 4000 <= 0.055


def test_autocorrelated_weeks_no_longer_over_reject():
    # AR(1) phi = 0.5 shocks, 8 + 8 weeks: independent-week SEs reject 8.5-9% of true nulls. The
    # widened SE rejects 6.9% (20,000 replicates): better, but 16 weeks cannot reach 6%.
    rejected = _gap_rejections(8, 8, 0.5, 4000)
    assert rejected == 296
    assert rejected / 4000 <= 0.075
    quiet = _gap_rejections(8, 8, 0.0, 4000)  # no correlation: slightly conservative
    assert quiet == 179
    assert 0.033 <= quiet / 4000 <= 0.05


def test_short_windows_get_no_correction_for_autocorrelated_weeks():
    """The disclosed limit: with the whole gap series AR(1) 0.5, 4 + 4 weeks reject 17.6% of true
    nulls (400,000 vectorized replicates); the same series at independent weeks rejects 5%."""
    rng = np.random.default_rng(SEED)
    rejected = {}
    for phi in (0.5, 0.0):
        gaps = lfilter([1.0], [1.0, -phi], rng.normal(0, 1, (2000, 68)), axis=1)[:, 60:]
        fits = [did.estimate_did(_gap_cells(row, 4)) for row in gaps]
        assert {f.serial_rho for f in fits} == {0.0}
        rejected[phi] = sum(f.p_value < 0.05 for f in fits)
    assert rejected == {0.5: 339, 0.0: 84}  # 17.0% and 4.2%


def test_few_clusters_say_which_df_they_used_and_fail_enough_clusters():
    rng = np.random.default_rng(SEED)
    cells = cells_of(panel(rng, step=50, pre_weeks=4, post_weeks=5), 4, 5)
    est = did.estimate_did(cells)
    shown = f"{est.df:.1f}"
    payload = response(est, cells, 4, 5)
    assert payload["df"] == pytest.approx(est.df) and not float(payload["df"]).is_integer()
    check = by_name(payload)["Enough clusters for relative-week inference"]
    assert check["passed"] is False
    assert f"Welch-Satterthwaite df ({shown}) instead of t(8)" in check["note"]
    assert f"t(df = {shown}, Welch-Satterthwaite)" in payload["verdict"]["method"]
    details = payload["interpretation"]["details"]
    assert details["statistics"]["df"] == pytest.approx(est.df)
    assert "(se) and degrees of freedom (df) are analytic" in details["notes"]
    assert f"df = {shown}, from the Welch-Satterthwaite rule" in details["notes"]
    assert "Welch-Satterthwaite" in payload["interpretation"]["executive"]["takeaway"]
    assert "bootstrap" not in str(payload).lower()


def test_the_few_cluster_tost_uses_the_same_df():
    rng = np.random.default_rng(SEED)
    cells = cells_of(panel(rng, step=0.0, pre_weeks=4, post_weeks=4, noise_sd=5.0), 4, 4)
    est = did.estimate_did(cells)
    verdict = did._verdict(est, SPEC, 25.0)  # SPEC's threshold: 25 ms
    expected = max(
        stats.t.sf((est.att + 25.0) / est.se, est.df),
        stats.t.cdf((est.att - 25.0) / est.se, est.df),
    )
    assert verdict["tost_p"] == pytest.approx(expected)
    # The interval is far inside +/-25 ms, so equivalence is declared.
    assert -25 < est.ci_low and est.ci_high < 25
    assert verdict["tost_p"] < 0.025 and verdict["state"] == "no_meaningful_change"


@pytest.mark.parametrize("g", [6, 7, 8, 9])
def test_few_cluster_size_holds_where_t_g_minus_1_over_rejects(g):
    """Seeded null: independent normal weekly gaps. Large-sample simulated rates for G = 6-9
    are 3.5-4.4% here against 5.6-6.3% for t(G - 1)."""
    rng = np.random.default_rng(SEED + g)
    reps = 2000
    rel = list(range(-(g // 2), g - g // 2))
    starts = [EVENT + dt.timedelta(7 * w) for w in rel]
    used = g_minus_1 = 0
    for gaps in rng.standard_normal((reps, g)):
        cells = pd.DataFrame(
            {"rel_period": rel, "period_start": starts, "treated_value": gaps, "control_value": 0.0}
        )
        est = did.estimate_did(cells)
        used += est.p_value < 0.05
        g_minus_1 += 2 * stats.t.sf(abs(est.t_stat), g - 1) < 0.05
    assert used / reps <= 0.06
    assert used < g_minus_1


def test_two_pre_weeks_cannot_be_checked_so_the_assumption_fails():
    rng = np.random.default_rng(SEED)
    cells = cells_of(panel(rng, step=50, pre_weeks=2), 2, 8)
    est = did.estimate_did(cells)
    assert est.pre_trend.p_value is None and est.pre_trend.passed is False
    payload = response(est, cells, 2, 8)
    assert by_name(payload)["Parallel pre-trends"]["passed"] is False
    assert "untested" in payload["interpretation"]["executive"]["takeaway"]


def test_fewer_than_two_bins_a_side_is_insufficient():
    rng = np.random.default_rng(SEED)
    cells = cells_of(panel(rng))
    with pytest.raises(InsufficientDataError):
        did.estimate_did(cells[cells["rel_period"] >= -1])
    with pytest.raises(InsufficientDataError):
        did.estimate_did(cells[cells["rel_period"] <= 0])
    with pytest.raises(InsufficientDataError):
        did.estimate_did(cells.iloc[0:0])


def test_constant_gaps_are_insufficient_not_infinite():
    cells = pd.DataFrame(
        {
            "rel_period": [-2, -1, 0, 1],
            "period_start": [EVENT + dt.timedelta(7 * w) for w in (-2, -1, 0, 1)],
            "treated_value": [5.0, 5.0, 6.0, 6.0],
            "control_value": [1.0, 1.0, 2.0, 2.0],
        }
    )
    with pytest.raises(InsufficientDataError):
        did.estimate_did(cells)


def test_a_huge_effect_never_reports_p_equal_to_zero():
    rel = list(range(-4, 4))
    cells = pd.DataFrame(
        {
            "rel_period": rel,
            "period_start": [EVENT + dt.timedelta(7 * w) for w in rel],
            "treated_value": [1e6 * (w >= 0) + 1e-9 * (w % 2) for w in rel],
            "control_value": [0.0] * 8,
        }
    )
    est = did.estimate_did(cells)
    assert est.few_clusters and 0 < est.p_value < 1e-50
    assert all(p.p_value is None or p.p_value > 0 for p in est.event_study)
    rel = list(range(-6, 6))  # 12 bins: analytic t, never exactly zero
    cells = pd.DataFrame(
        {
            "rel_period": rel,
            "period_start": [EVENT + dt.timedelta(7 * w) for w in rel],
            "treated_value": [1e6 * (w >= 0) + 1e-9 * (w % 2) for w in rel],
            "control_value": [0.0] * 12,
        }
    )
    assert 0 < did.estimate_did(cells).p_value < 1e-100


def test_monthly_dollar_impact_scales_the_att_and_its_interval():
    rng = np.random.default_rng(SEED)
    est = did.estimate_did(cells_of(panel(rng, step=2)))
    rate = did.monthly_dollar_impact(est, volume_per_day=100, value_per_unit=50, rate_pp=True)
    factor = 100 * (365.25 / 12) * 50 / 100
    assert rate == pytest.approx(
        {
            "per_month": est.att * factor,
            "ci_low": est.ci_low * factor,
            "ci_high": est.ci_high * factor,
        }
    )
    usd = did.monthly_dollar_impact(est, volume_per_day=10, value_per_unit=1, rate_pp=False)
    assert usd["per_month"] == pytest.approx(est.att * 10 * 365.25 / 12)
    assert did.monthly_dollar_impact(est, volume_per_day=0, value_per_unit=1, rate_pp=False) is None


def _serial_cells(pattern: list[float]) -> pd.DataFrame:
    rel = list(range(-6, 6))
    return pd.DataFrame(
        {
            "rel_period": rel,
            "period_start": [EVENT + dt.timedelta(7 * w) for w in rel],
            "treated_value": [z + 10 * (w >= 0) for z, w in zip(pattern, rel, strict=True)],
            "control_value": [0.0] * 12,
        }
    )


def test_negative_serial_correlation_passes_with_a_conservative_note():
    cells = _serial_cells([3.0 * (-1) ** w for w in range(-6, 6)])  # alternating: r1 near -1
    est = did.estimate_did(cells)
    assert est.lag1_autocorr is not None and est.lag1_autocorr < -0.4
    check = by_name(response(est, cells, 6, 6))["No serial correlation across relative weeks"]
    assert check["passed"] is True and "conservative" in check["note"]


def test_positive_serial_correlation_fails_its_assumption():
    # Residuals drift smoothly, so neighbouring weeks share their sign: r1 well above +0.4.
    cells = _serial_cells([5.0, 3.0, 1.0, -1.0, -3.0, -5.0, -5.0, -3.0, -1.0, 1.0, 3.0, 5.0])
    est = did.estimate_did(cells)
    assert est.lag1_autocorr is not None and est.lag1_autocorr > 0.4
    check = by_name(response(est, cells, 6, 6))["No serial correlation across relative weeks"]
    assert check["passed"] is False and "too narrow" in check["note"]


def _gappy_cells(rel: list[int], gaps: list[float]) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "rel_period": rel,
            "period_start": [EVENT + dt.timedelta(7 * w) for w in rel],
            "treated_value": gaps,
            "control_value": [0.0] * len(rel),
            "treated_n": [10 * (i + 1) for i in range(len(rel))],
            "control_n": [7] * len(rel),
        }
    )


def test_lag1_pairs_only_adjacent_weeks_across_dropped_bins():
    rel = [-6, -5, -3, -2, -1, 0, 1, 3, 4, 5]  # weeks -4 and 2 dropped
    gaps = [1.0, 4.0, -2.0, 3.0, 0.5, 12.0, 9.0, 11.5, 8.0, 10.0]
    est = did.estimate_did(_gappy_cells(rel, gaps))
    pre, post = np.array(gaps[:5]), np.array(gaps[5:])
    resid = dict(zip(rel, np.concatenate([pre - pre.mean(), post - post.mean()]), strict=True))
    pairs = [(resid[w], resid[w + 1]) for w in rel if w + 1 in resid]
    assert len(pairs) == 7  # (-6,-5) (-3,-2) (-2,-1) (-1,0) (0,1) (3,4) (4,5)
    a, b = np.array(pairs).T
    assert est.lag1_autocorr == pytest.approx(float(np.corrcoef(a, b)[0, 1]), abs=1e-12)
    naive = np.concatenate([pre - pre.mean(), post - post.mean()])
    assert est.lag1_autocorr != pytest.approx(float(np.corrcoef(naive[:-1], naive[1:])[0, 1]))


def test_lag1_is_none_with_fewer_than_two_adjacent_pairs():
    rel = [-6, -4, -3, 0, 2, 4]  # only (-4, -3) is adjacent
    cells = _gappy_cells(rel, [1.0, -2.0, 2.5, 10.0, 13.0, 9.5])
    est = did.estimate_did(cells)
    assert est.lag1_autocorr is None
    serial = by_name(response(est, cells))["No serial correlation across relative weeks"]
    assert serial["passed"] is True and "adjacent" in serial["note"]


def test_group_mean_counts_sum_the_surviving_bins_by_side():
    cells = _gappy_cells([-6, -5, -3, -2, -1, 0, 1, 3, 4, 5], [float(w) for w in range(10)])
    assert did.cell_counts(cells) == {
        "n_treated_pre": 10 + 20 + 30 + 40 + 50,
        "n_treated_post": 60 + 70 + 80 + 90 + 100,
        "n_control_pre": 35,
        "n_control_post": 35,
    }


def test_segment_names_keep_their_casing_at_the_start_of_a_sentence():
    assert [did._upper_first(s) for s in ("VIP", "Paid Social", "mobile", "")] == [
        "VIP",
        "Paid Social",
        "Mobile",
        "",
    ]


def test_serial_check_fires_rarely_under_the_null(null_sim):
    # Independent weekly gaps: the one-sided rule should almost never fail.
    assert float((null_sim["r1"] > 0.4).mean()) < 0.05


# --- Simulation under the pinned null DGP ----------------------------------------------------

REPS = 2000
G_PRE = G_POST = 8
OBS = 70  # rows per arm-week (10 a day)
ARM_WEEK_SD = 4.0  # shock shared by every row of one arm in one relative week
NOISE_SD = 20.0


def _simulate(step: float, rng: np.random.Generator) -> dict[str, np.ndarray]:
    """Within-week shared shocks: independent relative weeks; each arm-week has its own shock
    shared by all of its rows, plus a common week shock and row noise.

    Returns the gap estimator's ATT, SE, p and CI per replication, the pre-trend p, and the
    naive observation-level OLS (y ~ treated * post) SE and p of the same contrast.
    """
    g = G_PRE + G_POST
    rel = np.arange(-G_PRE, G_POST)
    post = rel >= 0
    common = rng.normal(0, 5.0, (REPS, g, 1))
    arm_week = rng.normal(0, ARM_WEEK_SD, (REPS, g, 2))
    rows = rng.normal(0, NOISE_SD, (REPS, g, 2, OBS))
    level = 100 + common + arm_week + np.array([0.0, 30.0])  # arm 1 = treated
    level[:, post, 1] += step
    y = level[..., None] + rows
    means = y.mean(axis=3)  # (REPS, g, 2)
    starts = [EVENT + dt.timedelta(7 * int(w)) for w in rel]
    out = {
        k: np.empty(REPS)
        for k in ("att", "se", "p", "low", "high", "pt_p", "r1", "naive_se", "naive_p")
    }
    for r in range(REPS):
        cells = pd.DataFrame(
            {
                "rel_period": rel,
                "period_start": starts,
                "treated_value": means[r, :, 1],
                "control_value": means[r, :, 0],
            }
        )
        est = did.estimate_did(cells)
        out["att"][r], out["se"][r], out["p"][r] = est.att, est.se, est.p_value
        out["low"][r], out["high"][r] = est.ci_low, est.ci_high
        out["pt_p"][r] = est.pre_trend.p_value
        out["r1"][r] = np.nan if est.lag1_autocorr is None else est.lag1_autocorr
    # Naive OLS on rows: the 2x2 cell means, residual variance pooled over 4 cells.
    cell = np.stack(
        [y[:, ~post, a, :].reshape(REPS, -1) for a in (0, 1)]
        + [y[:, post, a, :].reshape(REPS, -1) for a in (0, 1)],
        axis=1,
    )  # (REPS, 4, m)
    m = cell.shape[2]
    sigma2 = ((cell - cell.mean(axis=2, keepdims=True)) ** 2).sum(axis=(1, 2)) / (4 * m - 4)
    naive_att = (cell[:, 3].mean(1) - cell[:, 1].mean(1)) - (
        cell[:, 2].mean(1) - cell[:, 0].mean(1)
    )
    out["naive_se"] = np.sqrt(sigma2 * 4 / m)
    out["naive_p"] = 2 * stats.norm.sf(np.abs(naive_att / out["naive_se"]))
    assert np.allclose(naive_att, out["att"])  # balanced cells: the same point estimate
    return out


@pytest.fixture(scope="module")
def null_sim() -> dict[str, np.ndarray]:
    return _simulate(0.0, np.random.default_rng(SEED))


def test_null_false_positive_rate_is_nominal(null_sim):
    fpr = float((null_sim["p"] < 0.05).mean())
    # Slightly under 5% since the one-sided autocorrelation widening (these weeks are independent).
    assert 0.03 <= fpr <= 0.065, fpr
    coverage = float(((null_sim["low"] <= 0) & (0 <= null_sim["high"])).mean())
    assert coverage == pytest.approx(1 - fpr)


def test_gap_se_is_wider_than_naive_row_level_ols_se(null_sim):
    assert null_sim["se"].mean() > 1.5 * null_sim["naive_se"].mean()
    # The naive SE ignores the shared arm-week shocks and rejects far too often.
    assert float((null_sim["naive_p"] < 0.05).mean()) > 0.2
    # The gap SE tracks the real spread of the estimator, about 10% above it: the price of the
    # one-sided autocorrelation widening when the weeks are in fact independent.
    ratio = null_sim["se"].mean() / null_sim["att"].std()
    assert 1.0 <= ratio <= 1.18, ratio


def test_pre_trend_test_has_nominal_size_under_parallel_trends(null_sim):
    size = float((null_sim["pt_p"] < 0.05).mean())
    assert 0.035 <= size <= 0.065, size


def test_ci_coverage_with_a_planted_step():
    # Fresh draws, derived from SEED, independent of the null run's.
    sim = _simulate(10.0, np.random.default_rng(SEED).spawn(1)[0])
    coverage = float(((sim["low"] <= 10) & (10 <= sim["high"])).mean())
    assert 0.935 <= coverage <= 0.965, coverage
    assert sim["att"].mean() == pytest.approx(10, abs=0.2)


def test_serial_factor_matches_the_welch_se_expectation_on_unbalanced_windows():
    # A smooth drift gives strong positive lag-1 correlation within each side.
    pre = pd.Series(np.sin(np.arange(4) / 2.0), index=np.arange(-4, 0))
    post = pd.Series(np.sin(np.arange(12) / 2.0), index=np.arange(12))
    rho, factor = did.serial_adjustment(pre, post)
    assert rho > 0.3
    corr = rho ** np.abs(np.subtract.outer(np.arange(16), np.arange(16)))
    w = np.r_[-np.ones(4) / 4, np.ones(12) / 12]
    expects = sum(
        np.trace((np.eye(n) - 1 / n) @ block) / ((n - 1) * n)
        for n, block in ((4, corr[:4, :4]), (12, corr[4:, 4:]))
    )
    assert factor == pytest.approx(math.sqrt(w @ corr @ w / expects))
