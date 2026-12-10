"""The simulators plant the truth they claim to plant (so a "pass" means something).

A coverage check is only meaningful if the number it compares against is the real one. Each test
here recomputes a truth from first principles, or from a very large sample, and compares.
"""

import math

import numpy as np
import pandas as pd
import pytest
from scipy import stats

from app.validation import detector_checks as dc
from app.validation import forecast_checks as fc
from app.validation import hypothesis_checks as hc
from app.validation import model_checks as mc
from app.validation.core import rep_rng


def rng(seed: int = 1) -> np.random.Generator:
    return np.random.default_rng(seed)


# --- Hypothesis ---------------------------------------------------------------------------------


def test_lognormal_mean_formula():
    assert hc._lognormal_mean(3.0, 1.0) == pytest.approx(
        stats.lognorm(s=1.0, scale=math.exp(3.0)).mean()
    )
    assert hc._lognormal_mean(3.5, 0.9) == pytest.approx(math.exp(3.5 + 0.81 / 2))


def test_pareto_mean_is_the_lomax_mean_of_numpy_pareto():
    """numpy's Generator.pareto(a) is Lomax(a): mean 1/(a-1), median 2^(1/a) - 1."""
    for alpha in (2.5, 3.0):
        assert hc._pareto_mean(alpha) == pytest.approx(stats.lomax(alpha).mean())
        sample = rng().pareto(alpha, 2_000_000)
        assert np.median(sample) == pytest.approx(2 ** (1 / alpha) - 1, rel=0.01)
    assert rng().pareto(3.0, 4_000_000).mean() == pytest.approx(hc._pareto_mean(3.0), rel=0.02)


def test_lognormal_median_and_rank_biserial_truths():
    """Medians are exp(mu); P(B > A) for lognormals is Phi(delta / (sigma sqrt 2))."""
    r = rng()
    a, b = r.lognormal(3.0, 1.0, 1_000_000), r.lognormal(3.3, 1.0, 1_000_000)
    assert np.median(a) == pytest.approx(math.exp(3.0), rel=0.01)
    theta = float(stats.norm.cdf(0.3 / math.sqrt(2)))
    assert (b > a).mean() == pytest.approx(theta, abs=0.002)
    # the power-curve shift d for normal data: P(B > A) = Phi(d / sqrt 2)
    x, y = r.normal(0, 1, 1_000_000), r.normal(0.35, 1, 1_000_000)
    assert (y > x).mean() == pytest.approx(float(stats.norm.cdf(0.35 / math.sqrt(2))), abs=0.002)


def test_normal_with_unequal_spread_has_probability_half():
    r = rng()
    assert (r.normal(0, 3, 1_000_000) > r.normal(0, 1, 1_000_000)).mean() == pytest.approx(
        0.5, abs=0.002
    )


def test_clustered_binary_has_the_stated_mean_icc_and_anonymous_share():
    values, ids = hc._clustered_binary(rng(), first_id=0, n_customers=60_000, mean_p=0.10, rho=0.2)
    known = np.array([i is not None for i in ids])
    assert values.mean() == pytest.approx(0.10, abs=0.004)
    # 0.64 / 1.64 of rows are anonymous: NovaCart's 39% of sessions
    assert 1 - known.mean() == pytest.approx(0.39, abs=0.01)
    # intra-cluster correlation: the correlation of two sessions of the same customer
    frame = pd.DataFrame({"id": ids[known], "y": values[known]})
    frame["k"] = frame.groupby("id").cumcount()
    first = frame[frame["k"] == 0].set_index("id")["y"]
    second = frame[frame["k"] == 1].set_index("id")["y"]
    both = first.index.intersection(second.index)
    assert np.corrcoef(first[both], second[both])[0, 1] == pytest.approx(0.2, abs=0.02)
    # the anonymous rows are singleton clusters (None) and independent of each other
    assert set(ids[~known]) == {None}


def test_clustered_normal_has_unit_variance_and_the_stated_icc():
    values, ids = hc._clustered_normal(rng(), first_id=0, n_customers=60_000, mean=0.0, rho=0.3)
    known = np.array([i is not None for i in ids])
    assert values.std() == pytest.approx(1.0, abs=0.01)
    frame = pd.DataFrame({"id": ids[known], "y": values[known]})
    frame["k"] = frame.groupby("id").cumcount()
    first = frame[frame["k"] == 0].set_index("id")["y"]
    second = frame[frame["k"] == 1].set_index("id")["y"]
    both = first.index.intersection(second.index)
    assert np.corrcoef(first[both], second[both])[0, 1] == pytest.approx(0.3, abs=0.02)


def test_verdict_scenarios_have_the_standard_error_they_claim():
    """Threshold 2 pp, SE of the difference 0.5 pp (n = 7,200): the design that makes TOST easy."""
    se = math.sqrt(2 * 0.10 * 0.90 / 7200)
    assert 100 * se == pytest.approx(0.5, abs=0.01)
    assert math.sqrt(2 * 1.0 / 128) == pytest.approx(
        0.125, abs=0.001
    )  # means: threshold 0.5 = 4 SE


# --- Detectors ----------------------------------------------------------------------------------


def test_simpson_scenario_is_a_true_paradox():
    q2 = float(dc.Q2_SHARES @ dc.CHANNEL_RATES)
    q3 = float(dc.Q3_SHIFTED @ (dc.CHANNEL_RATES * 1.25))
    assert q2 == pytest.approx(0.0509)
    assert q3 == pytest.approx(0.0455)
    assert q3 < q2  # every channel rose 25% and the blended rate still fell
    # the non-paradoxes: unchanged channels with a mix shift (total falls, no channel rose) and a
    # consistent rise with an unchanged mix (total rises)
    assert float(dc.Q3_SHIFTED @ dc.CHANNEL_RATES) < q2
    assert float(dc.Q2_SHARES @ (dc.CHANNEL_RATES * 1.25)) > q2
    assert dc.Q2_SHARES.sum() == pytest.approx(1) and dc.Q3_SHIFTED.sum() == pytest.approx(1)


def test_simpson_funnel_frame_has_the_columns_the_detector_reads():
    frame = dc._funnel(rng(), dc.CHANNEL_RATES, dc.CHANNEL_RATES, dc.Q3_SHIFTED)
    assert set(frame["quarter"]) == {"2026-Q2", "2026-Q3"}
    overall = frame[frame["is_overall"]].set_index("quarter")
    channels = frame[~frame["is_overall"]].groupby("quarter")[["sessions", "orders"]].sum()
    assert (overall[["sessions", "orders"]] == channels).all().all()
    assert overall["sessions"].tolist() == [dc.SESSIONS, dc.SESSIONS]


def test_changepoint_series_plants_the_step_and_trend_in_noise_sd_units():
    pre, post, drift, sd = [], [], [], []
    for r in range(300):
        s = dc._series(rep_rng("t", r), step_sd=2.0).to_numpy()
        pre.append(s[: dc.BREAK_DAY].mean())
        post.append(s[dc.BREAK_DAY :].mean())
        t = dc._series(rep_rng("u", r), trend_sd=2.0).to_numpy()
        drift.append(np.polyfit(np.arange(dc.N_DAYS), t, 1)[0] * dc.N_DAYS)
        sd.append((dc._series(rep_rng("v", r), phi=0.5).to_numpy() - dc.LEVEL - dc.SEASON).std())
    # seasonal pattern averages to the same value in both parts to within a fraction of a unit
    assert np.mean(post) - np.mean(pre) == pytest.approx(2.0 * dc.NOISE_SD, abs=1.0)
    assert np.mean(drift) == pytest.approx(2.0 * dc.NOISE_SD, abs=1.0)  # total drift over the span
    assert np.mean(sd) == pytest.approx(dc.NOISE_SD, rel=0.08)  # AR(1) keeps the marginal SD


def test_ar1_noise_has_the_stated_autocorrelation():
    resid = dc._series(rng(), phi=0.5).to_numpy() - dc.LEVEL - dc.SEASON
    long_run = np.concatenate(
        [dc._series(rep_rng("w", r), phi=0.5).to_numpy() - dc.LEVEL - dc.SEASON for r in range(100)]
    )
    assert resid.size == dc.N_DAYS
    assert np.corrcoef(long_run[:-1], long_run[1:])[0, 1] == pytest.approx(0.5, abs=0.03)


def test_explore_scan_truth_cancels_so_null_segments_have_no_contrast_with_the_rest():
    truth = dc._truth_vector(rng(), dc.N_ALTERNATIVE)
    assert (truth == 1).sum() == (truth == -1).sum() == dc.N_ALTERNATIVE // 2
    assert truth.sum() == 0 and (truth == 0).sum() == dc.N_SEGMENTS - dc.N_ALTERNATIVE
    rates = dc.BASE_RATE + truth * dc.LIFT
    rest = (rates.sum() - rates) / (dc.N_SEGMENTS - 1)  # equal segment sizes
    assert rest[truth == 0] == pytest.approx(dc.BASE_RATE)  # a null segment equals its rest exactly
    assert (np.abs(rates[truth != 0] - rest[truth != 0]) > 0.03).all()  # alternatives really differ


# --- Models -------------------------------------------------------------------------------------


def test_confounded_data_has_the_naive_bias_the_check_relies_on():
    """True effect -2; the confounder pushes the naive coefficient to about +1 (wrong sign)."""
    frame = mc._confounded(rng(), -2.0, n=400_000)
    naive = np.polyfit(frame["t"], frame["y"], 1)[0]
    design = np.column_stack([np.ones(len(frame)), frame["t"], frame["x"]])
    adjusted = np.linalg.lstsq(design, frame["y"], rcond=None)[0][1]
    bias = 3.0 * 2 * 0.8 / math.sqrt(1.64) * math.sqrt(2 / math.pi)  # 3 x E[x|T=1] - E[x|T=0]
    assert naive == pytest.approx(-2.0 + bias, abs=0.05)
    assert naive > 0.9  # the wrong sign
    assert adjusted == pytest.approx(-2.0, abs=0.03)
    assert frame["t"].mean() == pytest.approx(0.5, abs=0.01)


def test_clustered_confounded_data_has_a_customer_level_treatment():
    frame, cluster = mc._clustered_confounded(rng(), -2.0)
    assert frame.groupby(cluster)["t"].nunique().max() == 1  # one treatment value per customer
    assert len(np.unique(cluster)) == 300


def test_did_daily_data_has_the_stated_gap_noise_and_effect():
    """Weekly treated-minus-control gaps have SD sqrt(2 (10^2/7 + 2^2)); the effect is post only."""
    gaps = []
    atts = []
    for r in range(250):
        daily = mc._daily(rep_rng("g", r), pre_weeks=8, post_weeks=8, effect=10.0)
        fit = mc._did(daily, 8, 8)
        gaps.extend(fit.gaps[fit.gaps.index < 0].to_numpy())
        atts.append(fit.att)
    assert np.std(gaps) == pytest.approx(mc._gap_sd(), rel=0.06)
    # SE of the mean ATT is about 3.0 / sqrt(250) = 0.19, so 0.6 is over 3 standard errors
    assert np.mean(atts) == pytest.approx(10.0, abs=0.6)  # a planted +10 is what DiD recovers


def test_did_differential_trend_is_per_week_and_bias_equals_slope_times_eight():
    atts = [
        mc._did(
            mc._daily(rep_rng("h", r), pre_weeks=8, post_weeks=8, differential_trend=1.0), 8, 8
        ).att
        for r in range(300)
    ]
    # SE of the mean ATT is about 3.0 / sqrt(300) = 0.17, so 0.6 is over 3 standard errors
    assert np.mean(atts) == pytest.approx(
        8.0, abs=0.6
    )  # post mean gap - pre mean gap = 8 weeks x 1


def _gap_values(**kwargs) -> np.ndarray:  # noqa: ANN003
    gaps = []
    for r in range(150):
        d = mc._daily(rep_rng("ar", r), pre_weeks=8, post_weeks=8, **kwargs)
        d["value"] = d["total"] / d["n"]
        wide = d.pivot_table(index="date", columns="arm", values="value")
        gaps.append((wide["treated"] - wide["control"]).to_numpy())
    return np.concatenate(gaps)


def test_did_with_ar1_weeks_keeps_the_marginal_noise_scale():
    ratio = np.std(_gap_values(phi=0.5)) / np.std(_gap_values())
    assert ratio == pytest.approx(1.0, abs=0.08)  # AR(1) is scaled to the same marginal variance


# --- Forecast and band --------------------------------------------------------------------------


def test_forecast_series_has_unit_scaled_noise_for_both_autocorrelations():
    for phi in (0.0, 0.5):
        season = np.tile(fc.WEEKLY, 20)[: fc.TRAIN_DAYS + fc.HORIZON]
        resid = np.concatenate(
            [fc._daily_series(rep_rng("f", r), phi) - 200.0 - season for r in range(200)]
        )
        assert resid.std() == pytest.approx(10.0, rel=0.05)


def test_prediction_interval_of_a_steady_series_covers_95_percent():
    """compute_expected_range is a 95% t prediction interval: exact coverage for iid normal data."""
    periods = fc._months(30)
    r = rng()
    covered = []
    for _ in range(400):
        series = r.normal(3.0, 0.15, 30)
        points = [{"period": p, "conversion_pct": v} for p, v in zip(periods, series, strict=True)]
        covered.append(
            fc._band_coverage(points, dict(zip(periods, series, strict=True)), "conversion_pct")
        )
    assert np.mean(covered) == pytest.approx(0.95, abs=0.01)
