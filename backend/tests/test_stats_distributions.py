"""Distribution summaries and plot payloads against hand-computed values."""

import numpy as np
import pytest
from scipy import stats

from app.schemas import DistributionResponse
from app.services import InsufficientDataError
from app.services.distributions import (
    describe,
    histogram_payload,
    iqr_outliers,
    kde_payload,
    qq_payload,
    trim_sensitivity,
)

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
    assert len(result.theoretical) == len(result.sample) == 99
    assert (
        result.theoretical[0]
        == pytest.approx(stats.norm.ppf(0.5 / 99))
        == pytest.approx(-2.5724, abs=1e-4)
    )
    assert result.sample[49] == pytest.approx(np.median(x))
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
    assert result.correlation > 0.98 and "depart" in headline(result)
    assert "depart" in headline(qq_payload(rng.uniform(size=2000)))
    assert headline(qq_payload(rng.normal(size=2000))).startswith("No strong departure")
    assert headline(qq_payload([1.0, 2.0, 3.0])).startswith("Too few")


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
