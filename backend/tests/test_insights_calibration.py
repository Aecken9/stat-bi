"""Null calibration and invariants for the Wave 6 insight engine (L-INSIGHTS cross-review fixes).

- Changepoint scan: seeded null rejection rates (iid, AR(1) 0.3 / 0.6, linear trend) stay near the
  nominal 5% even though the scan searches every split date, and a planted step is still found.
- Explore null simulation: >= 1000 runs of the pure service functions on a small synthetic upload
  (date column, categorical dimensions, binary and numeric metrics, numeric covariates) so all four
  families run; the empirical family-wise error / FDR stays near alpha.
- Session budget: distinct tests that share one SQL trace are not collapsed, and an Explore
  scan's own BH verdict is a floor for its members (B4).
"""

from __future__ import annotations

import datetime as dt
import math

import numpy as np
import pandas as pd
import pytest
from scipy.signal import lfilter

from app import schemas as s
from app.services import SEED, InsufficientDataError
from app.services.comparison import ResolvedComparisonWindow
from app.services.insights_budget import compute_session_budget
from app.services.insights_explore import (
    analytic_level_shift,
    analytic_rate_mix_candidate,
    finalize_explore_response,
    numeric_association_candidate,
    segment_vs_rest_candidates,
)

# --- 1. Changepoint null calibration --------------------------------------------------------

N_DAYS = 150
RUNS = 300
N_SIM = 199


def _series(values: np.ndarray) -> pd.Series:
    return pd.Series(values, index=pd.date_range("2026-01-01", periods=len(values), freq="D"))


def _null_series(kind: str, rng: np.random.Generator) -> pd.Series:
    eps = rng.standard_normal(N_DAYS + 100)
    if kind == "iid":
        x = eps[100:]
    elif kind.startswith("ar"):
        x = lfilter([1.0], [1.0, -float(kind[2:])], eps)[100:]
    elif kind == "trend":
        x = eps[100:] + 0.03 * np.arange(N_DAYS)
    elif kind == "trend_ar":
        x = lfilter([1.0], [1.0, -0.6], eps)[100:] + 0.03 * np.arange(N_DAYS)
    else:  # pragma: no cover
        raise AssertionError(kind)
    return _series(100.0 + x)


@pytest.mark.parametrize("kind", ["iid", "ar0.3", "ar0.6", "trend", "trend_ar"])
def test_changepoint_scan_is_calibrated_under_the_null(kind):
    """Rejection rate at 5% is near nominal for iid, autocorrelated and trending noise."""
    rng = np.random.default_rng(SEED)
    rejected = 0
    for _ in range(RUNS):
        try:
            res = analytic_level_shift(_null_series(kind, rng), n_sim=N_SIM)
        except InsufficientDataError:
            continue
        rejected += res.p_value < 0.05
    rate = rejected / RUNS
    # Nominal 5%; Monte Carlo s.e. at 300 runs is ~1.3 points, so allow roughly +-2.3 s.e.
    assert 0.01 <= rate <= 0.085, f"{kind}: null rejection rate {rate:.3f}"


def test_changepoint_scan_finds_a_planted_step_and_floors_its_p_value():
    rng = np.random.default_rng(SEED)
    x = 100.0 + rng.standard_normal(N_DAYS)
    x[90:] += 6.0
    res = analytic_level_shift(_series(x), n_sim=N_SIM)
    assert res.split_date == dt.date(2026, 1, 1) + dt.timedelta(days=90)
    assert res.estimate == pytest.approx(6.0, abs=1.0)
    assert res.p_value == pytest.approx(1.0 / (N_SIM + 1))  # floored at 1 / (B + 1)


def test_changepoint_scan_dates_a_mid_series_step_despite_a_trend():
    """Trend and step are fitted jointly, so a central step is not absorbed by the trend."""
    rng = np.random.default_rng(SEED)
    errors, found = [], 0
    for _ in range(20):
        eps = lfilter([1.0], [1.0, -0.3], rng.standard_normal(400))[100:]
        x = 100.0 + eps + 0.01 * np.arange(300)
        x[150:] += 1.5
        res = analytic_level_shift(_series(x), n_sim=N_SIM)
        errors.append(abs(res.split_index - 150))
        found += res.p_value < 0.05
    assert found >= 17  # power of a 1.5-sigma step in the middle of a trending series
    assert float(np.median(errors)) <= 3


def test_changepoint_scan_ignores_the_edges_of_the_series():
    """A step in the first 30 days cannot be dated: the search stays 30 days inside the series."""
    rng = np.random.default_rng(SEED)
    x = 100.0 + rng.standard_normal(N_DAYS)
    x[:12] += 8.0
    res = analytic_level_shift(_series(x), n_sim=N_SIM)
    assert 30 <= res.split_index <= N_DAYS - 30
    with pytest.raises(InsufficientDataError):
        analytic_level_shift(_series(x[:50]), n_sim=N_SIM)


def test_changepoint_scan_is_deterministic():
    x = _null_series("ar0.6", np.random.default_rng(3))
    assert analytic_level_shift(x, n_sim=N_SIM) == analytic_level_shift(x, n_sim=N_SIM)


# --- 2. Explore null simulation over all four families ---------------------------------------

NULL_RUNS = 1000
_WINDOW = ResolvedComparisonWindow(
    mode="custom",
    current_from=dt.date(2026, 3, 2),
    current_to=dt.date(2026, 4, 30),
    previous_from=dt.date(2026, 1, 1),
    previous_to=dt.date(2026, 3, 1),
    label="2026-03-02 – 2026-04-30 vs 2026-01-01 – 2026-03-01",
)
_PRESET = s.StatLabPreset(
    module="hypothesis", params={}, filters=s.Filters(dataset="synthetic-null")
)


def _null_table(rng: np.random.Generator) -> pd.DataFrame:
    n = 360
    dates = pd.date_range("2026-01-01", periods=120, freq="D").repeat(3)
    return pd.DataFrame(
        {
            "date": dates,
            "dim_a": rng.choice(["a1", "a2", "a3"], size=n),
            "dim_b": rng.choice(["b1", "b2", "b3", "b4"], size=n),
            "converted": rng.binomial(1, 0.25, size=n).astype(float),
            "value": rng.normal(50.0, 10.0, size=n),
            "cov1": rng.normal(size=n),
            "cov2": rng.normal(size=n),
        }
    )


def _scan_null_table(df: pd.DataFrame) -> list:
    candidates = []
    df = df.assign(
        period=np.where(df["date"] <= pd.Timestamp(_WINDOW.previous_to), "previous", "current")
    )
    for dim in ("dim_a", "dim_b"):
        # rate_mix on the binary metric
        g = df.groupby([dim, "period"])["converted"].agg(n="size", successes="sum").reset_index()
        g = g.rename(columns={dim: "segment", "period": "period_tag"})
        cand = analytic_rate_mix_candidate(
            finding_id=f"mix-{dim}",
            dimension=dim,
            metric="converted",
            is_binary=True,
            unit="pp",
            threshold=None,
            frame=g,
            window=_WINDOW,
            investigate=_PRESET,
            sql=[],
        )
        if cand is not None:
            candidates.append(cand)
        # segment_diff: segment vs rest for the binary and the numeric metric
        # dim_a is scanned on the binary metric, dim_b on the numeric one (as an upload would be).
        for metric, binary in (("converted", True), ("value", False)):
            if binary != (dim == "dim_a"):
                continue
            agg = (
                df.groupby(dim)[metric]
                .agg(n="size", total_val="sum", mean_val="mean", var_val="var")
                .reset_index()
                .rename(columns={dim: "segment"})
                .sort_values("n", ascending=False)
            )
            candidates.extend(
                segment_vs_rest_candidates(
                    dataset="synthetic-null",
                    filters=s.Filters(dataset="synthetic-null"),
                    metric=metric,
                    is_binary=binary,
                    unit="pp" if binary else "units",
                    dimension=dim,
                    agg_frame=agg,
                    sql=[],
                )
            )
    # changepoint on two daily series
    for metric in ("converted", "value"):
        daily = df.groupby("date")[metric].mean()
        try:
            step = analytic_level_shift(daily, n_sim=N_SIM)
        except InsufficientDataError:
            continue
        candidates.append(_changepoint_candidate(metric, step))
    # association of the numeric outcome with each covariate
    for cov in ("cov1", "cov2"):
        cand = numeric_association_candidate(
            dataset="synthetic-null",
            filters=s.Filters(dataset="synthetic-null"),
            outcome_name="value",
            outcome_binary=False,
            predictor_name=cov,
            frame=pd.DataFrame({"y": df["value"], "x": df[cov]}),
            sql=[],
        )
        if cand is not None:
            candidates.append(cand)
    return candidates


def _changepoint_candidate(metric, step):
    from app.services.insights_explore import ScanCandidate

    verdict = s.Verdict(
        state="inconclusive",
        estimate=step.estimate,
        ci_low=step.ci_low,
        ci_high=step.ci_high,
        ci_level=0.95,
        unit="units",
        threshold=None,
        p_value=step.p_value,
        tost_p=None,
        method="test",
        basis="mean",
    )
    return ScanCandidate(
        id=f"cp-{metric}",
        family="changepoint",
        title="t",
        summary="t",
        metric=metric,
        dimension=None,
        segment=None,
        verdict=verdict,
        evidence_level="descriptive",
        p_value=step.p_value,
        dollar_impact=None,
        standardized_effect=step.standardized_effect,
        small_cell=False,
        adjusted_estimate=None,
        investigate=_PRESET,
        sql=[],
    )


def test_explore_null_simulation_controls_family_wise_error():
    """1000 pure-noise tables: every family runs and BH-FDR keeps false discoveries near alpha."""
    rng = np.random.default_rng(SEED)
    families_seen: set[str] = set()
    runs_with_discovery = 0
    n_tests_seen: list[int] = []
    for _ in range(NULL_RUNS):
        candidates = _scan_null_table(_null_table(rng))
        families_seen.update(c.family for c in candidates)
        resp = finalize_explore_response(
            dataset="synthetic-null",
            comparison_window=_WINDOW.label,
            alpha=0.05,
            min_n=30,
            max_findings=100,
            candidates=candidates,
            top_sql=[],
        )
        n_tests_seen.append(resp.n_tests)
        runs_with_discovery += resp.n_significant > 0
    assert families_seen == {"rate_mix", "segment_diff", "changepoint", "association"}
    assert min(n_tests_seen) >= 10
    # With no true effects, FDR equals the probability of any discovery (FWER).
    rate = runs_with_discovery / NULL_RUNS
    assert rate <= 0.07, f"empirical FWER/FDR {rate:.3f} over {NULL_RUNS} null scans"


# --- 3. Session budget invariants -------------------------------------------------------------


def _record(
    rid: str,
    p: float | None,
    *,
    source: str = "kpi",
    label: str | None = None,
    metric: str | None = None,
    sql: str = "SELECT 1",
    **extra,
) -> s.SessionTestRecord:
    return s.SessionTestRecord(
        id=rid,
        ran_at="2026-12-09T10:00:00Z",
        source=source,
        label=label or rid,
        metric=metric or rid,
        p_value=p,
        verdict_state=None,
        sql=[s.SqlTraceEntry(label="q", sql=sql, params=[])],
        **extra,
    )


def test_distinct_tests_sharing_one_sql_trace_are_not_collapsed():
    kpis = [
        _record(f"kpi-{m}", p, label=f"{m} changed", metric=m)
        for m, p in (("sessions", 0.2), ("conversion", 0.03), ("revenue", 0.4), ("aov", 0.01))
    ]
    out = compute_session_budget(s.SessionBudgetRequest(tests=kpis))
    assert out.n_tests == 4
    assert [e.metric for e in out.entries] == ["sessions", "conversion", "revenue", "aov"]


def test_true_reruns_still_collapse_when_label_metric_and_sql_match():
    first = _record("a", 0.01, label="Conversion", metric="converted")
    again = _record("b", 0.01, label="Conversion", metric="converted")
    again = again.model_copy(update={"ran_at": "2026-12-09T11:00:00Z"})
    out = compute_session_budget(s.SessionBudgetRequest(tests=[first, again]))
    assert out.n_tests == 1
    assert out.entries[0].ran_at == "2026-12-09T11:00:00Z"


def test_a_scan_rejected_finding_cannot_become_significant_through_unrelated_tests():
    """B4: p = 0.008 in a 10-test scan has scan q = 0.08; two tiny-p tests must not flip it."""
    scan = dict(family_size=10, scan_id="scan-1", scan_p_values=[0.008])
    finding = _record("explore-1", 0.008, source="explore", label="Finding", metric="m", **scan)
    alone = compute_session_budget(s.SessionBudgetRequest(tests=[finding]))
    assert alone.entries[0].q_value == pytest.approx(0.08)
    assert alone.entries[0].fdr_significant is False

    others = [
        _record("kpi-1", 1e-6, sql="SELECT 2", label="x1", metric="x1"),
        _record("kpi-2", 1e-5, sql="SELECT 3", label="x2", metric="x2"),
    ]
    out = compute_session_budget(s.SessionBudgetRequest(tests=[finding, *others]))
    entry = next(e for e in out.entries if e.id == "explore-1")
    # Pooled BH alone would give 12 * 0.008 / 3 = 0.032 (significant); the scan's verdict stands.
    assert entry.q_value == pytest.approx(0.08)
    assert entry.fdr_significant is False
    assert entry.raw_significant is True and entry.flipped_by_fdr is True
    # The unrelated small-p tests keep their (valid) pooled q-values.
    assert all(e.fdr_significant for e in out.entries if e.id.startswith("kpi"))
    assert out.n_tests == 12
    assert math.isfinite(out.n_with_p)


def test_a_scan_member_missing_from_scan_p_values_still_gets_the_scan_floor():
    """A p-value that is not in the scan's vector fails safe instead of skipping the floor."""
    member = _record(
        "m",
        0.02,
        source="explore",
        family_size=4,
        scan_id="s",
        scan_p_values=[0.001, 0.5, 0.5, 0.5],
    )
    other = _record("o", 1e-9, sql="SELECT 2", label="o", metric="o")
    out = compute_session_budget(s.SessionBudgetRequest(tests=[member, other]))
    entry = next(e for e in out.entries if e.id == "m")
    # Scan family with the member added: 5 values, q(0.02) = 5 * 0.02 / 2 = 0.05 -> not < alpha.
    assert entry.q_value == pytest.approx(0.05)
    assert entry.fdr_significant is False
