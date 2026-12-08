"""Distribution summaries and plot payloads against hand-computed values."""

import numpy as np
import pytest
from scipy import stats

from app.schemas import DistributionResponse
from app.services import InsufficientDataError
from app.services.distributions import (
    concentration_payload,
    describe,
    fence_outliers,
    histogram_payload,
    iqr_outliers,
    kde_payload,
    qq_payload,
    tail_sensitivity,
    trim_sensitivity,
)
from app.services.inference import adjusted_boxplot_fences
from app.services.inference import concentration as infer_concentration

SMALL = [1, 2, 3, 4, 5, 6, 7, 8, 9, 100]


def orders(seed: int = 12) -> np.ndarray:
    rng = np.random.default_rng(seed)
    return np.r_[rng.lognormal(4.4, 0.6, 2000), [9000.0, 11000.0]]


def test_describe_known_values():
    result = describe(SMALL, trim_pct=10)
    x = np.array(SMALL, dtype=float)
    m2, m3, m4 = (np.mean((x - x.mean()) ** p) for p in (2, 3, 4))
    summary = result.summary
    assert (summary.mean, summary.median, summary.trimmed_mean, summary.n) == (14.5, 5.5, 5.5, 10)
    assert summary.skew == pytest.approx(m3 / m2**1.5)
    assert summary.kurtosis == pytest.approx(m4 / m2**2 - 3)
    assert result.sd == pytest.approx(x.std(ddof=1))
    assert (result.q1, result.q3) == (3.25, 7.75)
    assert "overstates" in result.interpretation.executive.headline


def test_describe_defaults_to_a_five_percent_trim():
    x = np.r_[np.arange(1.0, 40.0), 1000.0]
    assert describe(x).summary.trimmed_mean == pytest.approx(x[2:-2].mean())


def test_describe_symmetric_and_constant_and_missing():
    assert "fair summary" in describe(np.arange(100)).interpretation.executive.headline
    flat = describe([7.0, 7.0, 7.0, np.nan])
    assert (flat.summary.skew, flat.summary.kurtosis, flat.sd, flat.n_missing) == (0, 0, 0, 1)
    flat.interpretation.model_dump_json()
    assert not describe([1, 2, 3]).interpretation.details.assumptions[1].passed
    with pytest.raises(InsufficientDataError):
        describe([1.0, 2.0, np.nan])
    with pytest.raises(ValueError, match="trim_pct"):
        describe(SMALL, trim_pct=50)


def test_trim_sensitivity_cuts_each_tail():
    x = np.r_[np.arange(1.0, 100.0), 10000.0]
    result = trim_sensitivity(x)
    assert [p.trim_pct for p in result.points] == [0, 1, 2, 3, 4, 5]
    assert result.points[0].mean == pytest.approx(149.5)
    assert result.points[1].mean == pytest.approx(np.arange(2, 100).mean())
    assert result.points[5].mean == pytest.approx(np.arange(6, 96).mean())
    assert result.max_change_pct == pytest.approx(100 * (50.5 - 149.5) / 149.5)
    assert "depends heavily" in result.interpretation.executive.headline
    assert "stable" in trim_sensitivity(np.arange(100.0)).interpretation.executive.headline
    assert trim_sensitivity([-1.0, 0.0, 1.0]).max_change_pct is None
    with pytest.raises(ValueError):
        trim_sensitivity(x, [6])
    with pytest.raises(ValueError):
        trim_sensitivity(x, [])


def test_histogram_overflow_bin():
    x = orders()
    result = histogram_payload(x)
    assert result.overflow and len(result.counts) == 31 == len(result.bin_edges) - 1
    assert sum(result.counts) == x.size
    assert result.bin_edges[-2] == pytest.approx(np.quantile(x, 0.99))
    assert result.bin_edges[-1] == x.max()
    assert result.counts[-1] == int((x >= np.quantile(x, 0.99)).sum())
    assert np.diff(result.bin_edges[:-1]) == pytest.approx(np.diff(result.bin_edges[:2])[0])


def test_histogram_small_and_constant_samples():
    tiny = histogram_payload([0, 1, 2, 3, 4], bins=2)
    assert tiny.bin_edges == pytest.approx([0, 1.98, 3.96, 4])  # p99 = 3.96, then overflow
    assert tiny.counts == [2, 2, 1]
    flat = histogram_payload([3.0, 3.0])
    assert (flat.bin_edges, flat.counts, flat.overflow) == ([2.5, 3.5], [2], False)
    spiky = histogram_payload([0.0] * 999 + [5.0], bins=5)
    assert sum(spiky.counts) == 1000 and not spiky.overflow
    with pytest.raises(InsufficientDataError):
        histogram_payload([])


def test_kde_uses_silverman_bandwidth():
    x = np.random.default_rng(13).normal(0, 1, 4000)
    result = kde_payload(x, points=200)
    iqr = np.subtract(*np.percentile(x, [75, 25]))
    assert result.bandwidth == pytest.approx(0.9 * min(x.std(ddof=1), iqr / 1.34) * 4000**-0.2)
    # Hand-evaluated Gaussian kernel at one grid point.
    at = result.x[100]
    assert result.density[100] == pytest.approx(
        stats.norm.pdf((at - x) / result.bandwidth).mean() / result.bandwidth
    )
    assert np.trapezoid(result.density, result.x) == pytest.approx(0.99, abs=0.01)


def test_kde_resists_outliers_and_constant_input():
    clean = kde_payload(orders()[:-2]).bandwidth
    assert kde_payload(orders()).bandwidth == pytest.approx(clean, rel=0.05)
    flat = kde_payload([2.0] * 10)
    assert (flat.x, flat.density, flat.bandwidth) == ([], [], 0.0)
    mostly_zero = kde_payload([0.0] * 500 + [1.0])
    assert len(mostly_zero.density) == 100


def test_qq_plotting_positions():
    x = np.random.default_rng(14).normal(10, 2, 500)
    result = qq_payload(x)
    assert result.kind == "normal"
    assert result.clipped_points == []
    assert result.theoretical[0] == pytest.approx(stats.norm.ppf(0.5 / 500))
    assert result.theoretical[-1] == pytest.approx(stats.norm.ppf(499.5 / 500))
    assert result.sample[0] == pytest.approx(x.min())
    assert result.sample[-1] == pytest.approx(x.max())
    assert result.correlation > 0.99
    assert "depart" in qq_payload(orders()).interpretation.executive.headline
    assert len(qq_payload([1.0, 2.0, 4.0]).sample) == 3
    assert qq_payload([1.0] * 5).correlation is None


def test_iqr_outliers_known_values():
    result = iqr_outliers([1, 2, 3, 4, 5, 100])
    assert (result.q1, result.q3, result.upper_fence) == (2.25, 4.75, 8.5)
    assert [(o.id, o.value) for o in result.outliers] == [(5, 100.0)]
    assert result.share_pct == pytest.approx(100 / 6)
    assert "87.0% of the total" in result.interpretation.executive.takeaway


def test_iqr_outliers_ids_missing_values_and_sides():
    x = [np.nan, -50, 10, 11, 12, 13, 14, 90, 60]
    ids = np.arange(100, 109)
    upper = iqr_outliers(x, ids)
    assert [(o.id, o.value) for o in upper.outliers] == [(107, 90.0), (108, 60.0)]
    assert upper.n == 8
    assert [o.id for o in iqr_outliers(x, ids, side="lower").outliers] == [101]
    both = iqr_outliers(x, [f"order-{i}" for i in ids], side="both")
    assert [o.id for o in both.outliers] == ["order-107", "order-108", "order-101"]
    assert iqr_outliers([4.0] * 5).outliers == []
    with pytest.raises(ValueError, match="align"):
        iqr_outliers(x, [1])
    with pytest.raises(InsufficientDataError):
        iqr_outliers([1.0, np.nan, 2.0])


def test_payloads_compose_the_distribution_response():
    x = orders()
    description = describe(x)
    histogram, kde, qq = histogram_payload(x), kde_payload(x), qq_payload(x)
    DistributionResponse(
        summary=description.summary,
        histogram={"bin_edges": histogram.bin_edges, "counts": histogram.counts},
        kde={"x": kde.x, "density": kde.density},
        qq={"theoretical": qq.theoretical, "sample": qq.sample},
        outliers=iqr_outliers(x).outliers,
        sensitivity=trim_sensitivity(x).points,
        interpretation=description.interpretation,
        sql=[],
    ).model_dump_json()


# --- Verdicts must match the numbers --------------------------------------------------------


def headline(result) -> str:
    return result.interpretation.executive.headline


def test_tiny_samples_are_not_declared_safe():
    assert headline(describe([1, 2, 1000])).startswith("Too few observations")
    whale = trim_sensitivity(np.r_[np.ones(18), 1e6])
    assert whale.max_change_pct == 0
    assert headline(whale) == "Too few observations for trimming to remove any value"


def test_kde_takeaway_names_the_longer_tail():
    skewed = np.random.default_rng(0).lognormal(0, 1, 500)
    assert "on the right" in kde_payload(skewed).interpretation.executive.takeaway
    assert "on the left" in kde_payload(-skewed).interpretation.executive.takeaway
    normal = np.random.default_rng(1).normal(size=5000)
    assert "neither tail" in kde_payload(normal).interpretation.executive.takeaway


def test_qq_verdict_sees_beyond_the_plotted_quantiles():
    rng = np.random.default_rng(0)
    hidden_tail = np.r_[rng.normal(0, 1, 10000), np.full(40, 1000.0)]
    result = qq_payload(hidden_tail)
    assert len(result.clipped_points) == 40
    assert "depart" in headline(result)
    assert "depart" in headline(qq_payload(rng.uniform(size=2000)))
    assert headline(qq_payload(rng.normal(size=2000))).startswith("No strong departure")
    assert headline(qq_payload([1.0, 2.0, 3.0])).startswith("Too few")


def test_describe_keeps_mean_median_rule_and_tail_dominance():
    whales = orders()
    desc_all = describe(whales, unit="usd")
    assert desc_all.interpretation.evidence_level == "descriptive"
    assert "mean is what adds up to revenue" in desc_all.interpretation.executive.action.lower()
    assert "median is the typical order" in desc_all.interpretation.executive.action.lower()
    assert desc_all.tail_dominated is True
    assert desc_all.interpretation.details.statistics["tail_dominated"] == 1.0

    retail_only = whales[:-2]
    desc_retail = describe(retail_only, unit="usd")
    assert desc_retail.tail_dominated is False
    assert desc_retail.interpretation.details.statistics["tail_dominated"] == 0.0


def test_fence_outliers_uses_medcouple_for_skewed_positive_and_compares_methods():
    x = orders()
    ids = [f"ord-{i}" for i in range(x.size)]
    result = fence_outliers(x, ids, unit="usd")
    ref = adjusted_boxplot_fences(x)
    assert result.method == "medcouple"
    assert result.upper_fence == pytest.approx(ref.upper)
    assert result.iqr_upper_fence == pytest.approx(ref.classic_upper)
    assert result.medcouple == pytest.approx(ref.medcouple)
    assert result.n_medcouple == ref.n_above == len(result.outliers)
    assert result.n_iqr == int((x > ref.classic_upper).sum())
    assert result.n_medcouple < result.n_iqr
    assert result.n_log_iqr is not None and result.n_log_iqr <= result.n_medcouple
    # Whales are always at the top of the flagged list.
    assert [o.value for o in result.outliers[:2]] == [11000.0, 9000.0]

    # Symmetric data defaults to classic IQR.
    sym = np.random.default_rng(21).normal(500, 30, 1000)
    sym_res = fence_outliers(sym)
    assert sym_res.method == "iqr"

    # Explicit log_iqr works for positive data and rejects non-positive data.
    log_res = fence_outliers(x, method="log_iqr")
    assert log_res.method == "log_iqr"
    assert len(log_res.outliers) == result.n_log_iqr
    with pytest.raises(ValueError, match="strictly positive"):
        fence_outliers([-5.0, 1.0, 2.0, 3.0, 4.0], method="log_iqr")


def test_qq_lognormal_never_clips_and_normal_annotates_clipped_whales():
    x = orders()
    log_qq = qq_payload(x, kind="lognormal")
    assert log_qq.kind == "lognormal"
    assert log_qq.clipped_points == []
    assert log_qq.sample[-1] == pytest.approx(np.log(11000.0))
    assert log_qq.sample[-2] == pytest.approx(np.log(9000.0))
    assert log_qq.theoretical[-1] == pytest.approx(stats.norm.ppf((x.size - 0.5) / x.size))

    # Retail-only lognormal orders follow a straight line closely on log-normal Q-Q.
    retail_log_qq = qq_payload(x[:-2], kind="lognormal")
    assert retail_log_qq.correlation > 0.995
    assert "No strong departure" in headline(retail_log_qq)

    # Normal Q-Q annotates the whales in clipped_points instead of silently dropping them.
    norm_qq = qq_payload(x, kind="normal")
    assert norm_qq.kind == "normal"
    assert sorted(pt.sample for pt in norm_qq.clipped_points) == [9000.0, 11000.0]
    assert "annotated separately" in norm_qq.interpretation.executive.takeaway

    with pytest.raises(ValueError, match="strictly positive"):
        qq_payload([0.0, 1.0, 2.0, 3.0], kind="lognormal")


def test_tail_sensitivity_removes_top_tail_only():
    x = np.r_[np.arange(1.0, 100.0), 10000.0]  # n = 100
    result = tail_sensitivity(x, unit="usd")
    assert [p.top_pct for p in result.points] == [0.0, 0.1, 0.5, 1.0, 2.0, 5.0]
    assert [p.n_removed for p in result.points] == [0, 1, 1, 1, 2, 5]
    # Removing top 1% drops only 10000.0 — never touches 1.0 (unlike symmetric trim!).
    assert result.points[3].mean == pytest.approx(np.arange(1.0, 100.0).mean())
    assert result.points[3].median == pytest.approx(50.0)
    assert result.points[5].mean == pytest.approx(np.arange(1.0, 96.0).mean())
    assert "robustness check" in result.interpretation.executive.headline.lower()
    assert "mean is what adds up to revenue" in result.interpretation.executive.action.lower()


def test_concentration_and_lorenz_match_toolkit():
    x = orders()
    payload = concentration_payload(x)
    assert payload is not None
    ref = infer_concentration(x, top_pct=(0.1, 1.0), max_points=21)
    assert payload.concentration.top_0_1_pct_share == pytest.approx(ref.top[0].share_pct)
    assert payload.concentration.top_1_pct_share == pytest.approx(ref.top[1].share_pct)
    assert payload.top_0_1_pct_rows == ref.top[0].n_rows
    assert payload.gini == pytest.approx(ref.gini)
    assert len(payload.lorenz) == 21
    assert [pt.population_pct for pt in payload.lorenz] == [5.0 * i for i in range(21)]
    assert (payload.lorenz[0].value_pct, payload.lorenz[-1].value_pct) == (0.0, 100.0)
    assert all(
        a.value_pct <= b.value_pct for a, b in zip(payload.lorenz, payload.lorenz[1:], strict=False)
    )
    # Negatives or all-zero return None.
    assert concentration_payload([-1.0, 2.0, 3.0]) is None
    assert concentration_payload([0.0, 0.0, 0.0]) is None


def test_outlier_headline_names_the_fence_checked():
    result = iqr_outliers([-1000, 10, 11, 12, 13, 14, 15])
    assert headline(result) == "No observations lie beyond the upper fence"


def test_a_zero_mean_that_trimming_moves_is_not_called_stable():
    result = trim_sensitivity([-1.0] * 99 + [99.0])
    assert result.points[0].mean == 0 and result.points[-1].mean == -1
    assert result.max_change_pct is None
    assert "depends heavily" in result.interpretation.executive.headline
    assert "0.10 standard deviations" in result.interpretation.executive.takeaway
    symmetric = trim_sensitivity(np.arange(-50.0, 51.0))
    assert symmetric.max_change_pct is None
    assert "stable" in symmetric.interpretation.executive.headline


def test_skew_with_equal_mean_and_median_claims_no_direction():
    result = describe([-1.0] * 20 + [0.0] * 50 + [20.0])
    assert result.summary.mean == result.summary.median == 0 and result.summary.skew > 5
    headline = result.interpretation.executive.headline
    assert "strongly skewed" in headline
    assert "understates" not in headline and "overstates" not in headline
