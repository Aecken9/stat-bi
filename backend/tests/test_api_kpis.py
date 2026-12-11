"""The KPI strip and the revenue bridge against a seeded NovaCart (API.md Wave 5 pins 1-3, 5).

Every number is re-derived here from the views with scipy/statsmodels or by hand, not through
`services/inference.py`, so a mistake in the wiring or the estimand shows up as a mismatch.
"""

import math
from typing import Any

import numpy as np
import pandas as pd
import pytest
from scipy import stats
from statsmodels.stats.proportion import confint_proportions_2indep

from app import schemas as s

NOVACART = {"dataset": "novacart"}
STATISTICAL = {"filters": NOVACART, "lens": "statistical"}
TRADITIONAL = {"filters": NOVACART, "lens": "traditional"}
FLOWS = ("sessions", "revenue", "net_margin")
AUDIT_1_SHARES = {  # share of the Oct -> Nov log drop in revenue (stats-audit D5, audit 1)
    "calendar_days": 29.5,
    "traffic_per_day": -1.8,
    "conversion": 50.5,
    "aov": 21.9,
}


def post(client, url: str, body: dict[str, Any]) -> Any:
    response = client.post(url, json=body)
    assert response.status_code == 200, response.text
    return response.json()


def rounded(value: Any) -> Any:
    """Floats to 9 places: DuckDB's parallel sums can differ in the last bits between runs."""
    if isinstance(value, float):
        return round(value, 9)
    if isinstance(value, dict):
        return {k: rounded(v) for k, v in value.items()}
    return [rounded(v) for v in value] if isinstance(value, list) else value


def kpis_by_id(client, body: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {k["id"]: k for k in post(client, "/api/dashboard/kpis", body)["kpis"]}


@pytest.fixture(scope="module")
def kpis(api_client) -> dict[str, dict[str, Any]]:
    return kpis_by_id(api_client, STATISTICAL)


@pytest.fixture(scope="module")
def daily(novacart) -> pd.DataFrame:
    frame = novacart.execute(
        "SELECT date, sessions, orders, revenue, net_margin FROM vw_daily_kpis "
        "WHERE date BETWEEN DATE '2026-10-01' AND DATE '2026-11-30' ORDER BY date"
    ).df()
    frame["date"] = pd.to_datetime(frame["date"])
    return frame


def split(frame: pd.DataFrame, column: str) -> tuple[np.ndarray, np.ndarray]:
    month = frame["date"].dt.month
    return (
        frame.loc[month == 10, column].to_numpy(dtype=float),
        frame.loc[month == 11, column].to_numpy(dtype=float),
    )


# --- Shape and labels -----------------------------------------------------------------------


def test_the_strip_follows_pin_2(api_client):
    body = post(api_client, "/api/dashboard/kpis", STATISTICAL)
    model = s.KpisResponse.model_validate(body)
    assert body["comparison_window"] == "Nov 2026 vs Oct 2026"
    assert [k.id for k in model.kpis] == ["sessions", "conversion", "revenue", "aov", "net_margin"]
    by_id = {k["id"]: k for k in body["kpis"]}
    assert by_id["net_margin"]["label"] == "Net profit"  # D7: dollars, so not a "margin"
    for kpi in body["kpis"]:
        assert "lens" not in kpi  # D1, D3: no badge, no level interval
        assert kpi["verdict"]["ci_level"] == 0.95
        per_day = kpi["id"] in FLOWS
        assert kpi["basis"] == kpi["verdict"]["basis"]
        basis = "per_day" if per_day else {"conversion": "rate"}.get(kpi["id"], "mean")
        window = "Nov 2026 vs Oct 2026" + (" · per day" if per_day else "")
        assert (kpi["basis"], kpi["comparison_window"]) == (basis, window)
        assert ("per_day_value" in kpi) == per_day


def test_traditional_keeps_the_numbers_and_drops_the_verdicts(api_client, kpis):
    traditional = kpis_by_id(api_client, TRADITIONAL)
    for kpi_id, kpi in traditional.items():
        assert "verdict" not in kpi and "lens" not in kpi
        statistical = {k: v for k, v in kpis[kpi_id].items() if k != "verdict"}
        assert rounded(kpi) == rounded(statistical)


# --- Flows: per-day verdicts (D2) -----------------------------------------------------------


@pytest.mark.parametrize("kpi_id", FLOWS)
def test_flow_verdicts_test_the_per_day_change_they_show(kpis, daily, kpi_id):
    october, november = split(daily, kpi_id)
    assert (october.size, november.size) == (31, 30)
    kpi = kpis[kpi_id]
    verdict = kpi["verdict"]
    assert kpi["per_day_previous"] == pytest.approx(october.sum() / 31)
    assert kpi["per_day_value"] == pytest.approx(november.sum() / 30)
    # The headline and the test share one number: the raw per-day ratio.
    ratio = november.mean() / october.mean()
    assert verdict["estimate"] == pytest.approx(100 * (ratio - 1))
    assert verdict["relative_pct"] == pytest.approx(verdict["estimate"])
    assert kpi["delta_pct"] == pytest.approx(100 * (november.sum() / october.sum() - 1))
    # Welch t with a delta-method interval for mean_b / mean_a.
    va, vb = october.var(ddof=1) / 31, november.var(ddof=1) / 30
    df = (va + vb) ** 2 / (va**2 / 30 + vb**2 / 29)
    se = 100 * math.sqrt(vb + ratio**2 * va) / october.mean()
    q = stats.t.ppf(0.975, df)
    assert (verdict["ci_low"], verdict["ci_high"]) == pytest.approx(
        (verdict["estimate"] - q * se, verdict["estimate"] + q * se)
    )
    assert verdict["p_value"] == pytest.approx(2 * stats.t.sf(abs(verdict["estimate"]) / se, df))
    tost = max(
        stats.t.sf((verdict["estimate"] + 5) / se, df),
        stats.t.cdf((verdict["estimate"] - 5) / se, df),
    )
    assert verdict["tost_p"] == pytest.approx(tost)
    assert verdict["threshold"] == 5.0 and verdict["unit"] == "pct"
    assert "Day-of-week adjusted" in verdict["method"]


def test_sessions_held_steady_per_day_while_the_total_fell(kpis):
    sessions = kpis["sessions"]
    assert sessions["delta_pct"] == pytest.approx(-3.03, abs=0.01)  # 31 days vs 30
    assert sessions["verdict"]["estimate"] == pytest.approx(0.202, abs=0.001)
    assert sessions["verdict"]["state"] == "no_meaningful_change"
    assert sessions["verdict"]["tost_p"] < 0.025
    assert kpis["revenue"]["verdict"]["state"] == "inconclusive"
    assert kpis["revenue"]["verdict"]["estimate"] == pytest.approx(-7.55, abs=0.01)
    assert kpis["net_margin"]["verdict"]["state"] == "inconclusive"


def test_the_weekday_adjusted_estimate_is_in_the_details(kpis, daily):
    october, november = split(daily, "sessions")
    dates = daily["date"]
    weekday = dates.dt.day_of_week.to_numpy()
    y = np.r_[october, november]
    x = np.column_stack(
        [np.ones(61), (dates.dt.month == 11).to_numpy(dtype=float)]
        + [(weekday == d).astype(float) for d in range(1, 7)]
    )
    coef = np.linalg.lstsq(x, y, rcond=None)[0]
    base = coef[0] + coef[2:].sum() / 7
    adjusted = 100 * coef[1] / base
    assert f"{adjusted:+.2f}%".replace("-", "−") in kpis["sessions"]["verdict"]["method"]


# --- Conversion: clustered Newcombe (D4) ----------------------------------------------------


def test_conversion_is_newcombe_on_effective_counts_clustered_by_customer(kpis, novacart):
    sessions = novacart.execute(
        "SELECT month(date) AS m, session_id, customer_id, CAST(order_id IS NOT NULL AS INT) AS y "
        "FROM vw_sessions WHERE date BETWEEN DATE '2026-10-01' AND DATE '2026-11-30'"
    ).df()
    october, november = (sessions[sessions["m"] == m] for m in (10, 11))
    ka, na = int(october["y"].sum()), len(october)
    kb, nb = int(november["y"].sum()), len(november)
    assert (ka, na, kb, nb) == (600, 4620, 550, 4480)
    pa, pb = ka / na, kb / nb
    # Linearized scores of p_b - p_a summed per customer; anonymous sessions stand alone.
    scores = np.r_[-(october["y"] - pa) / na, (november["y"] - pb) / nb]
    ids = pd.concat([october, november])["customer_id"]
    cluster = np.where(ids.isna(), "s" + pd.concat([october, november])["session_id"].astype(str),
                       "c" + ids.astype("Int64").astype(str))  # fmt: skip
    totals = pd.Series(scores).groupby(cluster).sum()
    g = totals.size
    clustered = g / (g - 1) * float((totals**2).sum())
    deff = max(1.0, clustered / (pa * (1 - pa) / na + pb * (1 - pb) / nb))
    assert 1 < deff < 1.05  # 61% of sessions belong to customers; repeat visits cluster mildly
    low, high = confint_proportions_2indep(
        kb / deff, nb / deff, ka / deff, na / deff, method="newcomb", compare="diff"
    )
    verdict = kpis["conversion"]["verdict"]
    assert verdict["estimate"] == pytest.approx(100 * (pb - pa))
    assert (verdict["ci_low"], verdict["ci_high"]) == pytest.approx((100 * low, 100 * high))
    assert verdict["relative_pct"] == pytest.approx(kpis["conversion"]["delta_pct"])
    # Clustering widens the plain Newcombe interval (−2.075 to +0.657 pp, stats-audit §2).
    plain = confint_proportions_2indep(kb, nb, ka, na, method="newcomb", compare="diff")
    assert verdict["ci_low"] < 100 * plain[0] and verdict["ci_high"] > 100 * plain[1]
    assert (verdict["unit"], verdict["threshold"], verdict["state"]) == ("pp", 0.5, "inconclusive")
    assert verdict["p_value"] == pytest.approx(0.3126, abs=1e-4)
    assert verdict["tost_p"] > 0.5  # |−0.71| pp is past the 0.5 pp threshold


# --- AOV: retail mean with Welch's t (D8) ----------------------------------------------------


def test_aov_is_the_retail_mean_with_a_welch_interval(kpis, novacart):
    orders = novacart.execute(
        "SELECT month(date) AS m, CAST(gross_revenue AS DOUBLE) AS v, is_wholesale "
        "FROM vw_sessions WHERE order_id IS NOT NULL "
        "AND date BETWEEN DATE '2026-10-01' AND DATE '2026-11-30'"
    ).df()
    assert not orders["is_wholesale"].any()  # the default story: no whales in Oct or Nov
    october, november = (orders.loc[orders["m"] == m, "v"].to_numpy() for m in (10, 11))
    aov = kpis["aov"]
    assert (aov["previous"], aov["value"]) == pytest.approx((october.mean(), november.mean()))
    assert (aov["median_previous"], aov["median"]) == pytest.approx(
        (np.median(october), np.median(november))
    )
    assert aov["segment_note"] == "retail orders; no wholesale orders in Oct or Nov 2026"
    verdict = aov["verdict"]
    assert verdict["estimate"] == pytest.approx(november.mean() - october.mean())
    welch = stats.ttest_ind(november, october, equal_var=False)
    reference = welch.confidence_interval(0.95)
    assert (verdict["ci_low"], verdict["ci_high"]) == pytest.approx((reference.low, reference.high))
    assert (verdict["ci_low"], verdict["ci_high"]) == pytest.approx((-14.479, 8.546), abs=0.001)
    assert verdict["p_value"] == pytest.approx(welch.pvalue)
    assert verdict["p_value"] == pytest.approx(0.6132, abs=0.0001)
    assert verdict["tost_p"] == pytest.approx(0.3645, abs=0.0001)
    assert verdict["method"].startswith("Welch t interval")
    assert (verdict["unit"], verdict["basis"], verdict["threshold"]) == ("usd", "mean", 5.0)
    assert verdict["state"] == "inconclusive"


def test_aov_leaves_wholesale_out_when_the_window_has_some(api_client, novacart):
    # Last two full months: Aug (1 wholesale order) and Sep 2026 (2).
    filters = {"dataset": "novacart", "date_from": "2026-08-01", "date_to": "2026-09-30"}
    aov = kpis_by_id(api_client, {"filters": filters, "lens": "traditional"})["aov"]
    retail = novacart.execute(
        "SELECT AVG(CAST(gross_revenue AS DOUBLE)) FROM vw_sessions WHERE order_id IS NOT NULL "
        "AND NOT is_wholesale AND month = DATE '2026-09-01'"
    ).fetchone()[0]
    assert aov["value"] == pytest.approx(retail)
    assert aov["segment_note"] == (
        "retail orders; 3 wholesale orders left out (see the Order value card)"
    )


# --- D6: each tile runs its own test --------------------------------------------------------


def test_revenue_and_conversion_run_their_own_tests(kpis, daily):
    revenue, conversion = kpis["revenue"]["verdict"], kpis["conversion"]["verdict"]
    assert abs(revenue["p_value"] - conversion["p_value"]) > 0.01
    # The v1 strip showed p = 0.31 on both. It was a coincidence of two different tests:
    # Welch on daily revenue and the pooled z on conversion, rounded to two places.
    october, november = split(daily, "revenue")
    welch = stats.ttest_ind(november, october, equal_var=False).pvalue
    pooled = (600 + 550) / (4620 + 4480)
    z = (550 / 4480 - 600 / 4620) / math.sqrt(pooled * (1 - pooled) * (1 / 4620 + 1 / 4480))
    score = 2 * stats.norm.sf(abs(z))
    assert round(welch, 2) == round(score, 2) == 0.31
    assert welch == pytest.approx(0.3088, abs=1e-4) and score == pytest.approx(0.3080, abs=1e-4)


# --- Thresholds (pin 2) ---------------------------------------------------------------------


def test_thresholds_move_the_verdicts_not_the_numbers(api_client, kpis):
    body = STATISTICAL | {"thresholds": {"sessions": 4, "conversion": 2.5}}
    tuned = kpis_by_id(api_client, body)
    # Sessions per day: [−4.46%, +4.86%] is no longer inside ±4%.
    assert tuned["sessions"]["verdict"]["state"] == "inconclusive"
    assert tuned["sessions"]["verdict"]["threshold"] == 4
    # Conversion: [−2.09, +0.67] pp lies inside ±2.5 pp.
    assert tuned["conversion"]["verdict"]["state"] == "no_meaningful_change"
    assert tuned["conversion"]["verdict"]["tost_p"] < 0.025
    for kpi_id in ("sessions", "conversion"):
        for key in ("estimate", "ci_low", "ci_high", "p_value"):
            assert tuned[kpi_id]["verdict"][key] == pytest.approx(kpis[kpi_id]["verdict"][key])
    assert tuned["revenue"]["verdict"] == kpis["revenue"]["verdict"]  # defaults elsewhere


def test_too_little_data_is_insufficient_not_noise(api_client):
    nothing = {"dataset": "novacart", "channels": ["Carrier Pigeon"]}
    for kpi in kpis_by_id(api_client, {"filters": nothing, "lens": "statistical"}).values():
        verdict = s.Verdict.model_validate(kpi["verdict"])
        assert verdict.state == "insufficient_data"
        assert verdict.estimate is verdict.ci_low is verdict.p_value is verdict.tost_p is None


# --- Revenue bridge (pin 3, D5) -------------------------------------------------------------


@pytest.fixture(scope="module")
def bridge(api_client) -> dict[str, Any]:
    return post(api_client, "/api/dashboard/chart/revenue_bridge", STATISTICAL)


def test_the_bridge_reproduces_audit_1(bridge):
    data = bridge["data"]
    steps = {step["id"]: step for step in data["steps"]}
    assert list(steps) == list(AUDIT_1_SHARES)
    total = data["total_log_change"]
    for step_id, share in AUDIT_1_SHARES.items():
        assert 100 * steps[step_id]["log_change"] / total == pytest.approx(share, abs=0.1)
    assert (data["previous_total"], data["current_total"]) == pytest.approx((74146.20, 66335.75))
    assert data["total_pct"] == pytest.approx(-10.53, abs=0.01)


def test_the_bridge_adds_up(bridge, daily):
    data = bridge["data"]
    steps = {step["id"]: step for step in data["steps"]}
    a, b = (daily[daily["date"].dt.month == m] for m in (10, 11))
    factors = {
        "calendar_days": (31, 30),
        "traffic_per_day": (a["sessions"].sum() / 31, b["sessions"].sum() / 30),
        "conversion": tuple(100 * m["orders"].sum() / m["sessions"].sum() for m in (a, b)),
        "aov": tuple(m["revenue"].sum() / m["orders"].sum() for m in (a, b)),
    }
    for step_id, (previous, current) in factors.items():
        assert (steps[step_id]["previous"], steps[step_id]["current"]) == pytest.approx(
            (previous, current)
        )
        assert steps[step_id]["log_change"] == pytest.approx(math.log(current / previous))
    product = math.prod(steps[k]["current"] for k in steps) / 100
    assert product == pytest.approx(data["current_total"])  # days × traffic × conv × AOV
    assert sum(s["log_change"] for s in steps.values()) == pytest.approx(data["total_log_change"])
    assert sum(s["effect_usd"] for s in steps.values()) == pytest.approx(data["total_usd"])
    log_mean = data["total_usd"] / data["total_log_change"]
    for step in steps.values():
        assert step["effect_usd"] == pytest.approx(log_mean * step["log_change"])
        assert step["effect_pct"] == pytest.approx(100 * math.expm1(step["log_change"]))


def test_the_bridge_intervals_come_from_a_day_bootstrap(bridge, daily):
    overlay = s.RevenueBridgeOverlay.model_validate(bridge["lens_overlay"])
    assert (overlay.resamples, overlay.ci_level) == (2000, 0.95)
    by_id = {step.id: step for step in overlay.steps}
    assert by_id["calendar_days"].ci_low_usd is None and by_id["calendar_days"].ci_low_pct is None
    for step in bridge["data"]["steps"][1:]:
        interval = by_id[step["id"]]
        assert interval.ci_low_usd < step["effect_usd"] < interval.ci_high_usd
        assert interval.ci_low_pct < step["effect_pct"] < interval.ci_high_pct
    # Re-derive the conversion step's interval with an independent day bootstrap.
    a, b = (daily[daily["date"].dt.month == m] for m in (10, 11))
    rng = np.random.default_rng(11)
    draws = []
    for _ in range(2000):
        ra, rb = a.iloc[rng.integers(0, 31, 31)], b.iloc[rng.integers(0, 30, 30)]
        draws.append(
            math.log(rb["orders"].sum() / rb["sessions"].sum())
            - math.log(ra["orders"].sum() / ra["sessions"].sum())
        )
    low, high = np.quantile(draws, [0.025, 0.975])
    assert by_id["conversion"].ci_low_pct == pytest.approx(100 * math.expm1(low), abs=1.0)
    assert by_id["conversion"].ci_high_pct == pytest.approx(100 * math.expm1(high), abs=1.0)


def test_the_bridge_card_carries_the_revenue_verdict_and_window(bridge, kpis):
    assert bridge["verdict"] == kpis["revenue"]["verdict"]
    assert bridge["comparison_window"] == "Nov 2026 vs Oct 2026"
    assert bridge["evidence_level"] == "descriptive"
    assert "segment_note" not in bridge["data"]  # no wholesale orders in Oct or Nov
    assert bridge["sql"]


def test_the_net_profit_bridge_adds_a_margin_step(api_client, kpis):
    body = STATISTICAL | {"options": {"target": "net_profit"}}
    response = post(api_client, "/api/dashboard/chart/revenue_bridge", body)
    data = s.RevenueBridgeData.model_validate(response["data"])
    assert [step.id for step in data.steps][-1] == "margin_pct"
    assert data.current_total == pytest.approx(kpis["net_margin"]["value"])
    assert data.steps[-1].current == pytest.approx(
        100 * kpis["net_margin"]["value"] / kpis["revenue"]["value"]
    )
    assert sum(step.log_change for step in data.steps) == pytest.approx(data.total_log_change)
    assert response["verdict"] == kpis["net_margin"]["verdict"]


def test_traditional_bridge_has_bars_without_intervals(api_client, bridge):
    response = post(api_client, "/api/dashboard/chart/revenue_bridge", TRADITIONAL)
    assert "lens_overlay" not in response and "verdict" not in response
    assert rounded(response["data"]) == rounded(bridge["data"])
    assert response["comparison_window"] == "Nov 2026 vs Oct 2026"


def test_the_bridge_notes_wholesale_orders(api_client):
    filters = {"dataset": "novacart", "date_from": "2026-08-01", "date_to": "2026-09-30"}
    response = post(
        api_client,
        "/api/dashboard/chart/revenue_bridge",
        {"filters": filters, "lens": "traditional"},
    )
    assert response["data"]["segment_note"] == (
        "includes 3 wholesale orders, so its AOV differs from the retail AOV tile"
    )


def test_a_thin_slice_gets_bars_but_no_intervals(api_client):
    # Organic Search on tablets has fewer than 30 orders in Oct: the verdict says too little
    # data, so the card shows no bootstrap intervals either (CCR #7: data without overlay).
    filters = {"dataset": "novacart", "channels": ["Organic Search"], "devices": ["tablet"]}
    response = post(
        api_client,
        "/api/dashboard/chart/revenue_bridge",
        {"filters": filters, "lens": "statistical"},
    )
    assert response["verdict"]["state"] == "insufficient_data"
    assert "lens_overlay" not in response
    assert len(response["data"]["steps"]) == 4


def test_the_bridge_sql_re_executes(bridge, novacart):
    for entry in bridge["sql"]:
        assert entry["sql"].count("?") == len(entry["params"]), entry["label"]
        assert "vw_" in entry["sql"]
        assert novacart.execute(entry["sql"], entry["params"]).fetchall(), entry["label"]


@pytest.mark.parametrize(
    "filters",
    [
        {"dataset": "novacart", "channels": ["Carrier Pigeon"]},  # nothing to log
        {"dataset": "novacart", "date_from": "2026-11-01"},  # one month
    ],
)
def test_a_bridge_without_two_positive_months_is_insufficient_data(api_client, filters):
    response = api_client.post(
        "/api/dashboard/chart/revenue_bridge", json={"filters": filters, "lens": "statistical"}
    )
    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == "insufficient_data"
