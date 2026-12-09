"""Statistical & API tests for the Wave 6 insight engine (L-INSIGHTS).

Covers:
- `POST /api/insights/explore`: NovaCart planted signals, global BH-FDR parity, small-cell
  protection (`Alumni Pilot`), runtime budget, runnable presets, and seeded null simulation
  (empirical FDR <= 0.10 on 5-dim x 4-group pure-noise tables).
- `POST /api/insights/what-changed`: strict comparison-window coherence (`mom`, `qoq`, `custom`),
  no cross-window leakage, upload support, and runnable presets.
- `POST /api/insights/root-cause`: Kitagawa identity (`rate_effect + mix_effect == total_change`),
  NovaCart Q2->Q3 Simpson reversal on `channel` (+0.59 pp rate / -0.98 pp mix), continuous
  metrics, small-cell shrinkage, and upload support.
- `POST /api/insights/session-budget`: exact `scipy.stats.false_discovery_control(..., method="bh")`
  parity, `family_size` / `scan_id` / `scan_p_values` accounting, `(source, normalized_sql, params)`
  de-duplication, `flipped_by_fdr` detection, and concatenated SQL audit trail.
"""

from __future__ import annotations

import datetime as dt
import io
import time
from typing import Any

import numpy as np
import pandas as pd
import pytest
from scipy import stats

from app import schemas as s
from app.services import SEED, InsufficientDataError
from app.services.insights_budget import compute_session_budget

PRESET_MODELS = {
    "hypothesis": s.HypothesisRequest,
    "regression": s.RegressionRequest,
    "timeseries": s.TimeseriesRequest,
    "distribution": s.DistributionRequest,
    "event_impact": s.EventImpactRequest,
}

PRESET_URLS = {
    "hypothesis": "/api/statlab/hypothesis",
    "regression": "/api/statlab/regression",
    "timeseries": "/api/statlab/timeseries",
    "distribution": "/api/statlab/distribution",
    "event_impact": "/api/statlab/event-impact",
}


def _upload_csv_df(api_client: Any, df: pd.DataFrame, filename: str = "synth.csv") -> str:
    buf = io.StringIO()
    df.to_csv(buf, index=False)
    resp = api_client.post(
        "/api/datasets/upload",
        files={"file": (filename, buf.getvalue().encode("utf-8"), "text/csv")},
    )
    assert resp.status_code == 200, resp.text
    return resp.json()["dataset_id"]


def _assert_preset_valid_and_runs(api_client: Any, preset: s.StatLabPreset) -> None:
    body = {"filters": preset.filters.model_dump(mode="json", exclude_none=True), **preset.params}
    PRESET_MODELS[preset.module].model_validate(body)
    resp = api_client.post(PRESET_URLS[preset.module], json=body)
    assert resp.status_code == 200, (preset.module, body, resp.text)


# --- 1. Explore mode on NovaCart ------------------------------------------------------------


def test_explore_novacart_surfaces_planted_signals_and_protects_small_cells(api_client):
    t0 = time.perf_counter()
    resp = api_client.post(
        "/api/insights/explore",
        json={"filters": {"dataset": "novacart"}, "max_findings": 100},
    )
    elapsed = time.perf_counter() - t0
    assert resp.status_code == 200, resp.text
    assert elapsed < 3.0, f"Explore scan exceeded 3s budget: {elapsed:.2f}s"

    data = s.ExploreResponse.model_validate(resp.json())
    assert data.dataset == "novacart"
    assert data.fdr_method == "bh"
    assert data.alpha == pytest.approx(0.05)
    assert data.min_n == 30
    assert data.n_tests == len(data.findings) == 33
    assert data.n_significant == 4
    assert data.small_cells_suppressed == 1

    # Global BH-FDR exact parity with scipy across all tested hypotheses.
    ps = [f.p_value for f in data.findings if f.p_value is not None]
    qs = [f.q_value for f in data.findings if f.p_value is not None]
    expected_qs = stats.false_discovery_control(ps, method="bh")
    for got_q, exp_q in zip(qs, expected_qs, strict=True):
        assert got_q == pytest.approx(float(exp_q), rel=1e-6, abs=1e-12)

    by_id = {f.id: f for f in data.findings}

    # 1) SAVE20 adjusted margin drag (~-$41.41/order)
    promo = by_id["exp-confounding-promo"]
    assert promo.significant_after_fdr is True
    assert promo.evidence_level == "adjusted_association"
    assert promo.verdict.estimate == pytest.approx(-41.41, abs=0.1)
    assert promo.dollar_impact is not None and promo.dollar_impact.per_month < -3000.0

    # 2) Aug 12 mobile checkout latency step (+168.85 ms)
    latency = by_id["exp-changepoint-mobile-latency"]
    assert latency.significant_after_fdr is True
    assert latency.verdict.estimate == pytest.approx(168.85, abs=0.5)
    assert latency.verdict.relative_pct == pytest.approx(20.61, abs=0.5)
    assert latency.investigate.module == "event_impact"
    assert latency.investigate.params["event_date"] == "2026-08-12"

    # 3) Q3 Paid Social mix shift (-0.98 pp)
    mix = by_id["exp-ratemix-channel"]
    assert mix.significant_after_fdr is True
    assert mix.segment == "Paid Social"
    assert mix.verdict.estimate == pytest.approx(-0.9821, abs=0.01)
    assert mix.dollar_impact is not None and mix.dollar_impact.per_month < -4000.0

    # 4) Q3 wholesale AOV does NOT clear global BH-FDR at alpha = 0.05
    aov = by_id["exp-segment-aov-window"]
    assert aov.verdict.estimate == pytest.approx(22.54, abs=0.2)
    assert aov.significant_after_fdr is False

    # 5) Alumni Pilot (n = 18 < 30) flagged small_cell with hierarchical shrinkage (~14.75%)
    alumni = next(f for f in data.findings if f.segment == "Alumni Pilot")
    assert alumni.small_cell is True
    assert alumni.significant_after_fdr is False
    assert alumni.adjusted_estimate == pytest.approx(14.75, abs=0.25)

    # Default max_findings=20 still surfaces the small-cell warning at the bottom.
    resp_default = api_client.post(
        "/api/insights/explore",
        json={"filters": {"dataset": "novacart"}},
    )
    assert resp_default.status_code == 200
    default_data = s.ExploreResponse.model_validate(resp_default.json())
    assert len(default_data.findings) == 20
    assert any(f.small_cell and f.segment == "Alumni Pilot" for f in default_data.findings)

    # Every finding carries parameterized vw_* SQL and a runnable Stat Lab preset.
    for finding in default_data.findings:
        assert finding.sql, finding.id
        for entry in finding.sql:
            assert entry.sql.count("?") == len(entry.params)
            assert "vw_" in entry.sql
        _assert_preset_valid_and_runs(api_client, finding.investigate)


def test_explore_family_filter_and_comparison_mode(api_client):
    resp = api_client.post(
        "/api/insights/explore",
        json={
            "filters": {"dataset": "novacart"},
            "families": ["rate_mix"],
            "comparison_mode": "mom",
        },
    )
    assert resp.status_code == 200, resp.text
    data = s.ExploreResponse.model_validate(resp.json())
    assert data.comparison_window == "Nov 2026 vs Oct 2026"
    assert data.n_tests == 4
    assert all(f.family == "rate_mix" for f in data.findings)


# --- 2. Seeded null simulation (5 dims x 4 groups, empirical FDR <= 0.10) -------------------


def test_explore_null_simulation_controls_fdr(api_client, monkeypatch, tmp_path):
    """On pure-noise 5-dim x 4-group tables (SEED=20261203), empirical FDR stays <= 0.10."""
    monkeypatch.setenv("STATLENS_DATA_DIR", str(tmp_path))
    rng = np.random.default_rng(SEED)
    n_runs = 20
    n_rows = 400
    false_discovery_runs = 0

    for run_idx in range(n_runs):
        table: dict[str, Any] = {"metric": rng.normal(100.0, 15.0, size=n_rows)}
        for d in range(5):
            table[f"dim_{d}"] = rng.choice(["A", "B", "C", "D"], size=n_rows)
        ds_id = _upload_csv_df(api_client, pd.DataFrame(table), f"null_{run_idx}.csv")
        resp = api_client.post(
            "/api/insights/explore",
            json={"filters": {"dataset": ds_id}, "alpha": 0.05},
        )
        assert resp.status_code == 200, resp.text
        parsed = s.ExploreResponse.model_validate(resp.json())
        assert parsed.n_tests == 20  # 5 dimensions x 4 groups
        if parsed.n_significant > 0:
            false_discovery_runs += 1

    empirical_fdr = false_discovery_runs / n_runs
    assert empirical_fdr <= 0.10, (
        f"Empirical null FDR too high: {false_discovery_runs}/{n_runs} = {empirical_fdr:.3f}"
    )


def test_explore_upload_detects_planted_signal_and_small_cell(api_client, monkeypatch, tmp_path):
    monkeypatch.setenv("STATLENS_DATA_DIR", str(tmp_path))
    rng = np.random.default_rng(SEED)
    n_rows = 500
    groups = ["G1"] * 160 + ["G2"] * 160 + ["G3"] * 168 + ["Tiny"] * 12
    vals = rng.normal(50.0, 8.0, size=n_rows)
    vals[:160] += 12.0  # strong planted +1.5 SD lift in G1
    dates = [dt.date(2026, 1, 1) + dt.timedelta(days=i % 120) for i in range(n_rows)]
    df = pd.DataFrame({"event_date": dates, "segment": groups, "score": vals})

    ds_id = _upload_csv_df(api_client, df, "planted.csv")
    resp = api_client.post("/api/insights/explore", json={"filters": {"dataset": ds_id}})
    assert resp.status_code == 200, resp.text
    parsed = s.ExploreResponse.model_validate(resp.json())

    g1 = next(f for f in parsed.findings if f.segment == "G1")
    assert g1.significant_after_fdr is True
    assert g1.verdict.estimate is not None and g1.verdict.estimate > 8.0

    tiny = next(f for f in parsed.findings if f.segment == "Tiny")
    assert tiny.small_cell is True
    assert tiny.adjusted_estimate is not None
    assert parsed.small_cells_suppressed >= 1

    for finding in parsed.findings[:5]:
        _assert_preset_valid_and_runs(api_client, finding.investigate)


# --- 3. What-changed brief (strict window coherence) ----------------------------------------


def test_what_changed_strict_window_coherence_mom_and_qoq(api_client):
    # Default MoM -> Nov 2026 vs Oct 2026 (no Aug 12 latency step, no Q2->Q3 mix shift).
    resp_mom = api_client.post(
        "/api/insights/what-changed",
        json={"filters": {"dataset": "novacart"}},
    )
    assert resp_mom.status_code == 200, resp_mom.text
    mom = s.WhatChangedResponse.model_validate(resp_mom.json())
    assert mom.comparison_window == "Nov 2026 vs Oct 2026"
    assert len(mom.findings) == 3
    assert [f.rank for f in mom.findings] == [1, 2, 3]
    assert "No metric showed a clear change" in mom.headline
    for item in mom.findings:
        assert "Nov 2026 vs Oct 2026" in item.title
        assert "2026-Q3" not in item.title and "2026-08-12" not in item.title
        assert item.sql
        for entry in item.sql:
            assert entry.sql.count("?") == len(entry.params)
            assert "vw_" in entry.sql
        _assert_preset_valid_and_runs(api_client, item.investigate)

    # Explicit QoQ -> 2026-Q3 vs 2026-Q2 (Aug 12 mobile latency & Q3 Paid Social mix ARE in window).
    resp_qoq = api_client.post(
        "/api/insights/what-changed",
        json={"filters": {"dataset": "novacart"}, "comparison_mode": "qoq"},
    )
    assert resp_qoq.status_code == 200, resp_qoq.text
    qoq = s.WhatChangedResponse.model_validate(resp_qoq.json())
    assert qoq.comparison_window == "2026-Q3 vs 2026-Q2"
    assert len(qoq.findings) == 3
    ids = {f.id for f in qoq.findings}
    assert "wc-cp-latency-mobile" in ids
    assert "wc-channel-mix" in ids
    for item in qoq.findings:
        assert "2026-Q3 vs 2026-Q2" in item.title
        _assert_preset_valid_and_runs(api_client, item.investigate)


def test_what_changed_custom_window_and_errors(api_client):
    resp = api_client.post(
        "/api/insights/what-changed",
        json={
            "filters": {"dataset": "novacart"},
            "comparison_mode": "custom",
            "comparison_window": {
                "previous_from": "2026-06-01",
                "previous_to": "2026-07-31",
                "current_from": "2026-08-15",
                "current_to": "2026-10-15",
            },
        },
    )
    assert resp.status_code == 200, resp.text
    parsed = s.WhatChangedResponse.model_validate(resp.json())
    assert "Aug 15 – Oct 15, 2026 vs Jun 1 – Jul 31, 2026" == parsed.comparison_window

    # Missing comparison_window when custom -> 400 bad_filter
    bad = api_client.post(
        "/api/insights/what-changed",
        json={"filters": {"dataset": "novacart"}, "comparison_mode": "custom"},
    )
    assert bad.status_code == 400
    assert s.ErrorResponse.model_validate(bad.json()).error.code == "bad_filter"


# --- 4. Automated root cause ----------------------------------------------------------------


def test_root_cause_novacart_kitagawa_and_simpson(api_client):
    resp = api_client.post(
        "/api/insights/root-cause",
        json={"filters": {"dataset": "novacart"}},
    )
    assert resp.status_code == 200, resp.text
    rc = s.RootCauseResponse.model_validate(resp.json())
    assert rc.dataset == "novacart"
    assert rc.metric == "converted"
    assert rc.unit == "pp"
    assert rc.comparison_window == "2026-Q3 vs 2026-Q2"
    assert rc.overall_previous == pytest.approx(13.064, abs=0.01)
    assert rc.overall_current == pytest.approx(12.671, abs=0.01)
    assert rc.total_change == pytest.approx(-0.393, abs=0.01)

    by_dim = {d.dimension: d for d in rc.dimensions}
    assert set(by_dim) == {"channel", "device", "region", "tier"}
    assert rc.dimensions[0].dimension == "channel"

    ch = by_dim["channel"]
    assert ch.simpson_detected is True
    assert ch.rate_effect == pytest.approx(0.5891, abs=0.005)
    assert ch.mix_effect == pytest.approx(-0.9821, abs=0.005)
    assert ch.segments_up == 6 and ch.segments_total == 6
    assert ch.sign_test_p == pytest.approx(0.03125, abs=1e-5)
    assert ch.cmh_p is not None and ch.cmh_p == pytest.approx(0.127, abs=0.01)

    for dim in rc.dimensions:
        assert dim.rate_effect + dim.mix_effect == pytest.approx(dim.total_change, abs=1e-6)
        assert sum(d.rate_effect for d in dim.drivers) == pytest.approx(dim.rate_effect, abs=1e-6)
        assert sum(d.mix_effect for d in dim.drivers) == pytest.approx(dim.mix_effect, abs=1e-6)
        assert sum(d.previous_share_pct for d in dim.drivers) == pytest.approx(100.0, abs=0.01)
        assert sum(d.current_share_pct for d in dim.drivers) == pytest.approx(100.0, abs=0.01)
        assert dim.sql
        for entry in dim.sql:
            assert entry.sql.count("?") == len(entry.params)
            assert "vw_" in entry.sql
        _assert_preset_valid_and_runs(api_client, dim.investigate)


def test_root_cause_continuous_and_errors(api_client):
    resp = api_client.post(
        "/api/insights/root-cause",
        json={
            "filters": {"dataset": "novacart"},
            "metric": "aov",
            "dimensions": ["channel", "tier"],
        },
    )
    assert resp.status_code == 200, resp.text
    rc = s.RootCauseResponse.model_validate(resp.json())
    assert rc.unit == "usd"
    assert len(rc.dimensions) == 2
    for dim in rc.dimensions:
        assert dim.cmh_p is None
        assert dim.rate_effect + dim.mix_effect == pytest.approx(dim.total_change, abs=1e-5)
        assert sum(d.rate_effect for d in dim.drivers) == pytest.approx(dim.rate_effect, abs=1e-5)
        assert sum(d.mix_effect for d in dim.drivers) == pytest.approx(dim.mix_effect, abs=1e-5)

    bad_metric = api_client.post(
        "/api/insights/root-cause",
        json={"filters": {"dataset": "novacart"}, "metric": "not_a_metric"},
    )
    assert bad_metric.status_code == 400
    assert s.ErrorResponse.model_validate(bad_metric.json()).error.code == "bad_filter"

    bad_dim = api_client.post(
        "/api/insights/root-cause",
        json={"filters": {"dataset": "novacart"}, "dimensions": ["bogus"]},
    )
    assert bad_dim.status_code == 400
    assert s.ErrorResponse.model_validate(bad_dim.json()).error.code == "bad_filter"


def test_root_cause_uploaded_csv(api_client, monkeypatch, tmp_path):
    """Uploaded CSV with binary outcome, Simpson reversal, and a small-cell segment."""
    monkeypatch.setenv("STATLENS_DATA_DIR", str(tmp_path))
    rows: list[dict[str, Any]] = []
    # Period 1 (Jan 2026): A=80% share (conv 20%), B=20% share (conv 5%) -> ~17%
    # Period 2 (Feb 2026): A=30% share (conv 25%), B=68% share (conv 8%), Tiny=2% (n=10)
    # Both A and B rise in rate, yet overall falls due to mix!
    for i in range(400):
        day = f"2026-01-{(i % 31) + 1:02d}"
        rows.append({"dt": day, "seg": "A", "won": 1 if i < 80 else 0, "amount": 100.0 + (i % 7)})
    for i in range(100):
        day = f"2026-01-{(i % 31) + 1:02d}"
        rows.append({"dt": day, "seg": "B", "won": 1 if i < 5 else 0, "amount": 50.0 + (i % 5)})
    for i in range(150):
        day = f"2026-02-{(i % 28) + 1:02d}"
        rows.append({"dt": day, "seg": "A", "won": 1 if i < 38 else 0, "amount": 105.0 + (i % 7)})
    for i in range(340):
        day = f"2026-02-{(i % 28) + 1:02d}"
        rows.append({"dt": day, "seg": "B", "won": 1 if i < 27 else 0, "amount": 55.0 + (i % 5)})
    for i in range(10):
        day = f"2026-02-{(i % 28) + 1:02d}"
        rows.append({"dt": day, "seg": "Tiny", "won": 1 if i < 4 else 0, "amount": 80.0})

    ds_id = _upload_csv_df(api_client, pd.DataFrame(rows), "rc_upload.csv")
    resp = api_client.post(
        "/api/insights/root-cause",
        json={"filters": {"dataset": ds_id}, "metric": "won", "comparison_mode": "mom"},
    )
    assert resp.status_code == 200, resp.text
    rc = s.RootCauseResponse.model_validate(resp.json())
    assert rc.comparison_window == "Feb 2026 vs Jan 2026"
    assert rc.unit == "pp"
    seg_dim = rc.dimensions[0]
    assert seg_dim.dimension == "seg"
    assert seg_dim.rate_effect + seg_dim.mix_effect == pytest.approx(seg_dim.total_change, abs=1e-6)
    assert seg_dim.rate_effect > 0 and seg_dim.mix_effect < 0
    assert seg_dim.small_cells >= 1
    tiny_driver = next(d for d in seg_dim.drivers if d.segment == "Tiny")
    assert tiny_driver.small_cell is True
    assert tiny_driver.adjusted_value is not None


# --- 5. Session multiplicity budget ---------------------------------------------------------


def test_session_budget_exact_bh_parity_and_flipped_detection(api_client):
    ps = [0.3126, 0.931, 0.0001, 0.0001, 0.032, 0.441, 0.307]
    tests_payload = [
        {
            "id": f"t{i + 1}",
            "ran_at": f"2026-12-08T15:0{i}:00Z",
            "source": "hypothesis",
            "label": f"Test {i + 1}",
            "metric": "converted",
            "p_value": p,
            "verdict_state": "clear_change" if p < 0.05 else "inconclusive",
            "sql": [{"label": f"Q{i + 1}", "sql": "SELECT ? AS x FROM vw_sessions", "params": [i]}],
        }
        for i, p in enumerate(ps)
    ]
    resp = api_client.post(
        "/api/insights/session-budget",
        json={"alpha": 0.05, "tests": tests_payload},
    )
    assert resp.status_code == 200, resp.text
    budget = s.SessionBudgetResponse.model_validate(resp.json())
    assert budget.n_tests == 7
    assert budget.n_with_p == 7
    assert budget.n_raw_significant == 3
    assert budget.n_fdr_significant == 2
    assert budget.badge_text == "7 tests this session · FDR-adjusted"
    assert budget.warning is not None and "1 of 3" in budget.warning

    expected_qs = stats.false_discovery_control(ps, method="bh")
    for entry, exp_q in zip(budget.entries, expected_qs, strict=True):
        assert entry.q_value == pytest.approx(float(exp_q), abs=1e-12)
        assert entry.raw_significant == (entry.p_value < 0.05)
        assert entry.fdr_significant == (entry.q_value < 0.05)
        assert entry.flipped_by_fdr == (entry.raw_significant and not entry.fdr_significant)

    # t5 (p = 0.032 -> q = 0.07467) is flipped by BH-FDR.
    assert budget.entries[4].flipped_by_fdr is True
    assert len(budget.sql) == 7
    assert [e.label for e in budget.sql] == [f"[t{i + 1}] Q{i + 1}" for i in range(7)]


def test_session_budget_deduplication_and_family_size_expansion():
    # 1) Identical (source, normalized_sql, params, label, metric) re-runs update ran_at and do
    #    not double count.
    req = s.SessionBudgetRequest.model_validate(
        {
            "alpha": 0.05,
            "tests": [
                {
                    "id": "a1",
                    "ran_at": "2026-12-08T10:00:00Z",
                    "source": "hypothesis",
                    "label": "Oct vs Nov",
                    "metric": "converted",
                    "p_value": 0.02,
                    "verdict_state": "clear_change",
                    "sql": [
                        {
                            "label": "Q",
                            "sql": "SELECT  *  FROM vw_sessions WHERE month = ?",
                            "params": ["2026-11"],
                        }
                    ],
                },
                {
                    "id": "a2",
                    "ran_at": "2026-12-08T10:05:00Z",
                    "source": "hypothesis",
                    "label": "Oct vs Nov",
                    "metric": "converted",
                    "p_value": 0.02,
                    "verdict_state": "clear_change",
                    "sql": [
                        {
                            "label": "Q",
                            "sql": "SELECT *\nFROM vw_sessions\nWHERE month = ?",
                            "params": ["2026-11"],
                        }
                    ],
                },
            ],
        }
    )
    res = compute_session_budget(req)
    assert res.n_tests == 1
    assert len(res.entries) == 1
    assert res.entries[0].ran_at == "2026-12-08T10:05:00Z"

    # 2) Explore scan family_size expansion with shared scan_id (no double-counting).
    scan_ps = [0.0001, 0.0002, 0.001, 0.016] + [0.40] * 14  # 18 hypotheses
    req_scan = s.SessionBudgetRequest.model_validate(
        {
            "alpha": 0.05,
            "tests": [
                {
                    "id": "e1",
                    "ran_at": "2026-12-08T11:00:00Z",
                    "source": "explore",
                    "label": "SAVE20",
                    "metric": "net_margin",
                    "p_value": 0.0001,
                    "verdict_state": "clear_change",
                    "sql": [{"label": "Promo", "sql": "SELECT 1 FROM vw_sessions", "params": []}],
                    "family_size": 18,
                    "scan_id": "scan-42",
                    "scan_p_values": scan_ps,
                },
                {
                    "id": "e2",
                    "ran_at": "2026-12-08T11:00:00Z",
                    "source": "explore",
                    "label": "Q3 wholesale AOV",
                    "metric": "gross_revenue",
                    "p_value": 0.016,
                    "verdict_state": "clear_change",
                    "sql": [{"label": "AOV", "sql": "SELECT 2 FROM vw_sessions", "params": []}],
                    "family_size": 18,
                    "scan_id": "scan-42",
                    "scan_p_values": scan_ps,
                },
            ],
        }
    )
    res_scan = compute_session_budget(req_scan)
    assert res_scan.n_tests == 18
    assert res_scan.n_with_p == 18
    expected_full = stats.false_discovery_control(scan_ps, method="bh")
    # p = 0.0001 is rank 1 of 18 (monotone min over j >= 1 -> 0.0002 * 18 / 2 = 0.0018)
    assert res_scan.entries[0].q_value == pytest.approx(float(expected_full[0]), abs=1e-12)
    # p = 0.016 is rank 4 of 18 -> q = 0.016 * 18 / 4 = 0.072 (flipped by FDR!)
    assert res_scan.entries[1].q_value == pytest.approx(float(expected_full[3]), abs=1e-12)
    assert res_scan.entries[1].flipped_by_fdr is True

    # 3) Conservative family_size fallback when scan_p_values is omitted (extra p = 1.0).
    req_cons = s.SessionBudgetRequest.model_validate(
        {
            "alpha": 0.05,
            "tests": [
                {
                    "id": "c1",
                    "ran_at": "2026-12-08T12:00:00Z",
                    "source": "explore",
                    "label": "Single logged finding",
                    "metric": "converted",
                    "p_value": 0.01,
                    "verdict_state": "clear_change",
                    "sql": [{"label": "S", "sql": "SELECT 3 FROM vw_sessions", "params": []}],
                    "family_size": 10,
                }
            ],
        }
    )
    res_cons = compute_session_budget(req_cons)
    assert res_cons.n_tests == 10
    assert res_cons.entries[0].q_value == pytest.approx(0.10, abs=1e-12)
    assert res_cons.entries[0].flipped_by_fdr is True

    # 4) Empty session
    res_empty = compute_session_budget(s.SessionBudgetRequest(tests=[]))
    assert res_empty.n_tests == 0
    assert res_empty.badge_text == "0 tests this session · FDR-adjusted"
    assert res_empty.warning is None
    assert res_empty.sql == []


# --- 7. Campaign conversion scan is customer-clustered (W7a) --------------------------------


def _campaign_clusters(rng: np.random.Generator, *, correlated: bool) -> pd.DataFrame:
    """Campaign 1: 60 customers x 6 sessions. Campaign 2: 400 single-session customers.

    With `correlated`, a campaign-1 customer converts in all six sessions or none (half of them),
    so the 360 sessions carry the information of about 60; otherwise outcomes are independent.
    """
    rows = []
    for cust in range(60):
        orders = 6 * int(rng.random() < 0.5) if correlated else int(rng.binomial(6, 0.5))
        rows.append((1, cust, 6, orders))
    for cust in range(100, 500):
        rows.append((2, cust, 1, int(rng.random() < 0.4)))
    return pd.DataFrame(rows, columns=["campaign_id", "customer_id", "sessions", "orders"])


def test_campaign_vs_rest_widens_with_repeat_customers_and_matches_independent_otherwise():
    from app.services import inference as inf
    from app.services.insights_explore import campaign_vs_rest_clustered

    rng = np.random.default_rng(SEED)
    clustered_frame = _campaign_clusters(rng, correlated=True)
    test = campaign_vs_rest_clustered(clustered_frame, 1, threshold_pp=0.5)
    rest = clustered_frame[clustered_frame.campaign_id == 2]
    mine = clustered_frame[clustered_frame.campaign_id == 1]
    ka, na = int(rest.orders.sum()), int(rest.sessions.sum())
    kb, nb = int(mine.orders.sum()), int(mine.sessions.sum())
    independent = inf.proportion_difference(ka, na, kb, nb)
    assert test.diff_pp == pytest.approx(independent.diff_pp)
    # Design effect by hand from the cluster-robust SE: well above 1 (about the cluster size).
    cluster = inf.cluster_ratio_difference(
        rest.orders.to_numpy(float),
        mine.orders.to_numpy(float),
        n_a=rest.sessions.to_numpy(float),
        n_b=mine.sessions.to_numpy(float),
        cluster_a=rest.customer_id.tolist(),
        cluster_b=mine.customer_id.tolist(),
    )
    pa, pb = ka / na, kb / nb
    deff = cluster.se**2 / (pa * (1 - pa) / na + pb * (1 - pb) / nb)
    assert test.design_effect == pytest.approx(deff)
    assert 3.0 < deff < 6.5
    assert test.n_clusters == 460
    # The interval is wider and the p-value larger than the independent-sessions ones.
    assert test.ci_high_pp - test.ci_low_pp > 1.5 * (independent.ci_high_pp - independent.ci_low_pp)
    assert test.p_value > independent.p_value
    assert "design effect" in test.method and "clustered by customer" in test.method

    # Anonymous sessions (null customer) are singleton clusters: the design effect is about 1
    # and the result is the independent Newcombe one.
    rng = np.random.default_rng(SEED + 1)
    anon = pd.DataFrame(
        {
            "campaign_id": np.r_[np.ones(300, int), np.full(500, 2)],
            "customer_id": np.full(800, np.nan),
            "sessions": np.ones(800, int),
            "orders": np.r_[rng.binomial(1, 0.3, 300), rng.binomial(1, 0.25, 500)],
        }
    )
    flat = campaign_vs_rest_clustered(anon, 1)
    base = inf.proportion_difference(
        int(anon.orders[300:].sum()), 500, int(anon.orders[:300].sum()), 300
    )
    assert flat.design_effect == pytest.approx(1.0, abs=0.02)
    assert flat.p_value == pytest.approx(base.p_value, rel=0.03)
    assert flat.ci_low_pp == pytest.approx(base.ci_low_pp, abs=0.1)
    with pytest.raises(InsufficientDataError):
        campaign_vs_rest_clustered(anon[anon.campaign_id == 1], 1)  # nothing to compare with


def test_explore_campaign_findings_are_customer_clustered(api_client):
    resp = api_client.post(
        "/api/insights/explore", json={"filters": {"dataset": "novacart"}, "max_findings": 100}
    )
    data = s.ExploreResponse.model_validate(resp.json())
    campaigns = [f for f in data.findings if f.id.startswith("exp-campaign-")]
    assert len(campaigns) == 18
    for finding in campaigns:
        assert "clustered by customer" in finding.verdict.method
        assert "Exact binomial" not in finding.verdict.method
        labels = [entry.label for entry in finding.sql]
        assert "Sessions and orders per campaign and customer" in labels
        assert finding.verdict.p_value == finding.p_value
    by_name = {f.segment: f for f in campaigns}
    # Repeat customers barely cluster within campaigns on NovaCart (design effect 1.00-1.04), so
    # the honest p-values sit close to the old binomial ones; before: Win-Back 0.0549, Cart
    # Recovery 0.0780, Alumni 0.3004, Holiday Search 1.0 (an exact test vs the pooled rate).
    assert by_name["Win-Back Series"].p_value == pytest.approx(0.0447, abs=1e-3)
    assert by_name["Cart Recovery"].p_value == pytest.approx(0.0545, abs=1e-3)
    assert by_name["Alumni Pilot"].p_value == pytest.approx(0.3023, abs=1e-3)
    assert by_name["Holiday Search"].p_value == pytest.approx(0.9743, abs=1e-3)
    assert by_name["Win-Back Series"].significant_after_fdr is False
    assert data.n_tests == 33 and data.n_significant == 4  # unchanged: no finding flips


def test_explore_keeps_campaign_shrinkage_at_a_large_alpha(api_client):
    """The penalized tau must not make the interval search fail and drop to the pooled rate."""
    resp = api_client.post(
        "/api/insights/explore",
        json={"filters": {"dataset": "novacart"}, "max_findings": 100, "alpha": 0.5},
    )
    data = s.ExploreResponse.model_validate(resp.json())
    alumni = next(f for f in data.findings if f.segment == "Alumni Pilot")
    assert alumni.adjusted_estimate == pytest.approx(14.92, abs=0.01)  # pooled would be 13.x
