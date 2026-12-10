"""Tests for the governed BI query layer (backend/app/services/bi_queries.py)."""

from __future__ import annotations

import ast
import datetime as dt
import re
import shutil
from pathlib import Path
from types import SimpleNamespace

import duckdb
import numpy as np
import pandas as pd
import pytest

from app.schemas import Filters, SqlTraceEntry
from app.services import bi_queries as bq
from app.services.distributions import describe, iqr_outliers
from app.services.hypothesis import compare_two_groups
from app.services.modeling import naive_vs_adjusted

BASE_TABLE_PATTERN = re.compile(
    r"\b(?:dim_customers|dim_campaigns|dim_products|fact_sessions|fact_orders)\b",
    re.IGNORECASE,
)


def _normalize_cell(value: object) -> object:
    if isinstance(value, np.ndarray):
        return [_normalize_cell(v) for v in value.tolist()]
    if isinstance(value, list):
        return [_normalize_cell(v) for v in value]
    if isinstance(value, (pd.Timestamp, dt.datetime)):
        return value.date().isoformat()
    if isinstance(value, dt.date):
        return value.isoformat()
    if isinstance(value, (np.floating, float)):
        return None if np.isnan(value) else round(float(value), 8)
    if isinstance(value, (np.integer, int)) and not isinstance(value, bool):
        return int(value)
    if isinstance(value, (np.bool_, bool)):
        return bool(value)
    if pd.isna(value):
        return None
    return value


def _frame_signature(df: pd.DataFrame) -> tuple[list[str], list[tuple[object, ...]]]:
    cols = list(df.columns)
    rows = [tuple(_normalize_cell(v) for v in row) for row in df.itertuples(index=False, name=None)]
    return cols, rows


def assert_trace_reexecutes(
    conn: duckdb.DuckDBPyConnection,
    result: bq.QueryResult,
    *,
    check_views_only: bool = True,
) -> None:
    """Verify every trace entry validates against SqlTraceEntry and reproduces the same rows."""
    assert result.trace, "QueryResult.trace must not be empty"
    for entry in result.trace:
        validated = SqlTraceEntry.model_validate(entry)
        assert validated.label.strip()
        assert validated.sql.strip()
        if check_views_only:
            assert not BASE_TABLE_PATTERN.search(validated.sql), (
                f"Query references a base table directly instead of vw_* views:\n{validated.sql}"
            )
        replayed = conn.execute(validated.sql, validated.params).df()
        assert _frame_signature(replayed) == _frame_signature(result.frame), (
            f"Re-executed SQL for {validated.label!r} did not match returned frame"
        )


@pytest.fixture(scope="module")
def strict_readonly_conn(novacart_path: Path, tmp_path_factory: pytest.TempPathFactory):
    """Read-only DuckDB connection with enable_external_access=False on an isolated copy.

    Uses a copy so DuckDB does not complain about differing config on the session's `novacart`
    connection handle.
    """
    copy_path = tmp_path_factory.mktemp("novacart_strict") / "novacart.duckdb"
    shutil.copyfile(novacart_path, copy_path)
    conn = duckdb.connect(
        str(copy_path),
        read_only=True,
        config={"enable_external_access": False},
    )
    try:
        yield conn
    finally:
        conn.close()


# --- Hygiene & static invariants ------------------------------------------------------------


def test_bi_queries_has_no_fastapi_imports():
    source_path = Path(bq.__file__).resolve()
    tree = ast.parse(source_path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert not alias.name.startswith("fastapi")
        elif isinstance(node, ast.ImportFrom) and node.module:
            assert not node.module.startswith("fastapi")


def test_build_filter_clause_defaults_and_validation():
    assert bq.build_filter_clause(None) == ("", [])
    empty_filters = Filters(dataset="novacart", channels=[], regions=[], devices=[], tiers=[])
    assert bq.build_filter_clause(empty_filters) == ("", [])

    # Accepts duck-typed filter objects as well as schemas.Filters.
    duck_filters = SimpleNamespace(
        date_from="2026-04-01",
        date_to="2026-09-30",
        channels=["Paid Social", "Email"],
        regions=[],
        devices=["mobile"],
        tiers=None,
    )
    where_sql, params = bq.build_filter_clause(duck_filters)
    assert where_sql == (
        "WHERE date >= CAST(? AS DATE) AND date <= CAST(? AS DATE)"
        " AND channel IN (?, ?) AND device IN (?)"
    )
    assert params == ["2026-04-01", "2026-09-30", "Paid Social", "Email", "mobile"]

    # Inverted date range is rejected.
    with pytest.raises(ValueError, match="date_from"):
        bq.build_filter_clause(
            Filters(
                dataset="novacart",
                date_from=dt.date(2026, 10, 1),
                date_to=dt.date(2026, 9, 30),
            )
        )

    # Invalid alias / date_col rejected.
    with pytest.raises(ValueError, match="alias"):
        bq.build_filter_clause(None, alias="s; DROP TABLE fact_sessions")
    with pytest.raises(ValueError, match="date column"):
        bq.build_filter_clause(None, date_col="1=1; --")


# --- Metadata, KPIs, and DATA_SPEC view reconciliation --------------------------------------


def test_filter_options_and_dataset_row_counts(strict_readonly_conn):
    opts_res = bq.get_filter_options(strict_readonly_conn)
    assert_trace_reexecutes(strict_readonly_conn, opts_res)
    row = opts_res.frame.iloc[0]
    assert row["channels"] == [
        "Direct",
        "Email",
        "Organic Search",
        "Paid Search",
        "Paid Social",
        "Referral",
    ]
    assert row["regions"] == [
        "Midwest",
        "Northeast",
        "Pacific NW",
        "Southeast",
        "Southwest",
        "West",
    ]
    assert row["devices"] == ["desktop", "mobile", "tablet"]
    assert row["tiers"] == ["Plus", "Standard", "VIP"]
    assert pd.Timestamp(row["date_min"]).date() == dt.date(2025, 12, 1)
    assert pd.Timestamp(row["date_max"]).date() == dt.date(2026, 11, 30)

    counts_res = bq.get_dataset_row_counts(strict_readonly_conn)
    assert_trace_reexecutes(strict_readonly_conn, counts_res)
    counts = dict(zip(counts_res.frame["table_name"], counts_res.frame["row_count"], strict=True))
    assert counts == {
        "dim_campaigns": 18,
        "dim_customers": 4500,
        "dim_products": 120,
        "fact_orders": 7634,
        "fact_sessions": 59000,
    }


def test_default_totals_equal_data_spec_views(novacart):
    default_filters = Filters(dataset="novacart")

    # 1. Monthly KPIs match vw_monthly_kpis exactly.
    monthly_res = bq.get_monthly_kpis(novacart, default_filters)
    assert_trace_reexecutes(novacart, monthly_res)
    monthly = monthly_res.frame
    view_monthly = novacart.execute(
        "SELECT month, sessions, orders, conversion_rate * 100.0 AS conversion_pct,"
        " revenue, aov, net_margin FROM vw_monthly_kpis ORDER BY month"
    ).df()
    assert len(monthly) == 12
    assert int(monthly["sessions"].sum()) == 59000
    assert int(monthly["orders"].sum()) == 7634
    np.testing.assert_array_equal(
        monthly["sessions"].to_numpy(), view_monthly["sessions"].to_numpy()
    )
    np.testing.assert_array_equal(monthly["orders"].to_numpy(), view_monthly["orders"].to_numpy())
    np.testing.assert_allclose(monthly["conversion_pct"], view_monthly["conversion_pct"], rtol=1e-9)
    np.testing.assert_allclose(monthly["revenue"], view_monthly["revenue"], rtol=1e-9)
    np.testing.assert_allclose(monthly["aov"], view_monthly["aov"], rtol=1e-9)
    np.testing.assert_allclose(monthly["net_margin"], view_monthly["net_margin"], rtol=1e-9)

    # Check exact Oct vs Nov 2026 KPI figures.
    by_period = monthly.set_index("period")
    assert int(by_period.loc["2026-10", "sessions"]) == 4620
    assert int(by_period.loc["2026-10", "orders"]) == 600
    assert by_period.loc["2026-10", "conversion_pct"] == pytest.approx(100 * 600 / 4620, rel=1e-9)
    assert by_period.loc["2026-10", "revenue"] == pytest.approx(74146.20, abs=0.01)
    assert by_period.loc["2026-10", "net_margin"] == pytest.approx(43077.22, abs=0.01)

    assert int(by_period.loc["2026-11", "sessions"]) == 4480
    assert int(by_period.loc["2026-11", "orders"]) == 550
    assert by_period.loc["2026-11", "conversion_pct"] == pytest.approx(100 * 550 / 4480, rel=1e-9)
    assert by_period.loc["2026-11", "revenue"] == pytest.approx(66335.75, abs=0.01)
    assert by_period.loc["2026-11", "net_margin"] == pytest.approx(37747.38, abs=0.01)

    # 2. Month orders reconcile to monthly KPIs for 2026-10 and 2026-11.
    mo_res = bq.get_month_orders(novacart, default_filters, ("2026-10", "2026-11"))
    assert_trace_reexecutes(novacart, mo_res)
    mo = mo_res.frame
    assert len(mo) == 600 + 550
    for period in ("2026-10", "2026-11"):
        sub = mo[mo["period"] == period]
        assert len(sub) == int(by_period.loc[period, "orders"])
        assert sub["gross_revenue"].sum() == pytest.approx(
            by_period.loc[period, "revenue"], abs=1e-6
        )
        assert sub["net_margin"].sum() == pytest.approx(
            by_period.loc[period, "net_margin"], abs=1e-6
        )

    # 3. Channel funnel matches vw_channel_funnel for Q2 and Q3, and Overall equals channel sums.
    ch_res = bq.get_channel_funnel(novacart, default_filters)
    assert_trace_reexecutes(novacart, ch_res)
    ch = ch_res.frame
    ch_rows = ch[~ch["is_overall"]]
    overall_rows = ch[ch["is_overall"]].set_index("quarter")
    assert len(ch_rows) == 12
    assert len(overall_rows) == 2

    view_q = novacart.execute(
        """
        SELECT
            channel,
            strftime(month, '%Y') || '-Q' || CAST(quarter(month) AS VARCHAR) AS quarter,
            SUM(sessions) AS sessions,
            SUM(orders) AS orders,
            SUM(spend) AS spend
        FROM vw_channel_funnel
        WHERE month BETWEEN DATE '2026-04-01' AND DATE '2026-09-01'
        GROUP BY ALL
        ORDER BY channel, quarter
        """
    ).df()
    np.testing.assert_array_equal(ch_rows["sessions"].to_numpy(), view_q["sessions"].to_numpy())
    np.testing.assert_array_equal(ch_rows["orders"].to_numpy(), view_q["orders"].to_numpy())
    np.testing.assert_allclose(ch_rows["spend"], view_q["spend"], rtol=1e-9)

    assert int(overall_rows.loc["2026-Q2", "sessions"]) == 14850
    assert int(overall_rows.loc["2026-Q2", "orders"]) == 1940
    assert overall_rows.loc["2026-Q2", "spend"] == pytest.approx(12975.0, abs=0.01)
    assert int(overall_rows.loc["2026-Q3", "sessions"]) == 15500
    assert int(overall_rows.loc["2026-Q3", "orders"]) == 1964
    assert overall_rows.loc["2026-Q3", "spend"] == pytest.approx(15709.0, abs=0.01)
    assert (
        overall_rows.loc["2026-Q3", "conversion_pct"]
        < overall_rows.loc["2026-Q2", "conversion_pct"]
    )

    # Every individual channel rises Q2 -> Q3 (T2 Simpson's Paradox).
    piv = ch_rows.pivot(index="channel", columns="quarter", values="conversion_pct")
    assert (piv["2026-Q3"] > piv["2026-Q2"]).all()

    # 4. Campaigns match vw_campaign_performance exactly.
    camp_res = bq.get_campaigns(novacart, default_filters)
    assert_trace_reexecutes(novacart, camp_res)
    camp = camp_res.frame
    view_camp = novacart.execute(
        "SELECT campaign_id, sessions, orders, spend, revenue, roi"
        " FROM vw_campaign_performance ORDER BY conversion_rate DESC, campaign_id ASC"
    ).df()
    assert len(camp) == 18
    assert camp.iloc[0]["campaign_name"] == "Alumni Pilot"
    assert int(camp.iloc[0]["sessions"]) == 18
    assert int(camp.iloc[0]["orders"]) == 4
    assert camp.iloc[0]["conversion_pct"] == pytest.approx(100 * 4 / 18, rel=1e-9)
    np.testing.assert_array_equal(
        camp["campaign_id"].to_numpy(), view_camp["campaign_id"].to_numpy()
    )
    np.testing.assert_array_equal(camp["sessions"].to_numpy(), view_camp["sessions"].to_numpy())
    np.testing.assert_array_equal(camp["orders"].to_numpy(), view_camp["orders"].to_numpy())
    np.testing.assert_allclose(camp["spend"], view_camp["spend"], rtol=1e-9)
    np.testing.assert_allclose(camp["revenue"], view_camp["revenue"], rtol=1e-9)
    np.testing.assert_allclose(camp["roi"], view_camp["roi"], rtol=1e-9)

    # 5. AOV quarters, order values, and promo summary match DATA_SPEC T4 & T5.
    aov_res = bq.get_aov_quarters(novacart, default_filters)
    assert_trace_reexecutes(novacart, aov_res)
    aov = aov_res.frame.set_index("period")
    assert int(aov.loc["2026-Q2", "orders"]) == 1940
    assert aov.loc["2026-Q2", "mean_order_value"] == pytest.approx(127.77, abs=0.01)
    assert aov.loc["2026-Q2", "median_order_value"] == pytest.approx(93.30, abs=0.01)
    assert int(aov.loc["2026-Q3", "orders"]) == 1964
    assert aov.loc["2026-Q3", "mean_order_value"] == pytest.approx(150.31, abs=0.01)
    assert aov.loc["2026-Q3", "median_order_value"] == pytest.approx(89.60, abs=0.01)

    ov_res = bq.get_order_values(novacart, default_filters)
    assert_trace_reexecutes(novacart, ov_res)
    ov = ov_res.frame
    assert len(ov) == 1940 + 1964
    assert int(ov[ov["period"] == "2026-Q3"]["is_wholesale"].sum()) == 6
    assert int(ov[ov["period"] == "2026-Q2"]["is_wholesale"].sum()) == 0
    assert ov[ov["period"] == "2026-Q3"]["gross_revenue"].sum() == pytest.approx(
        aov.loc["2026-Q3", "revenue"], abs=1e-6
    )

    promo_res = bq.get_promo_summary(novacart, default_filters)
    assert_trace_reexecutes(novacart, promo_res)
    promo = promo_res.frame.set_index("group")
    assert int(promo.loc["SAVE20", "customers"]) == 911
    assert int(promo.loc["No promo", "customers"]) == 2368
    assert int(promo.loc["SAVE20", "orders"]) == 2066
    assert int(promo.loc["No promo", "orders"]) == 5568
    assert promo.loc["SAVE20", "mean_ltv"] == pytest.approx(649.99, abs=0.01)
    assert promo.loc["No promo", "mean_ltv"] == pytest.approx(174.77, abs=0.01)
    assert promo.loc["SAVE20", "mean_net_margin"] - promo.loc["No promo", "mean_net_margin"] == (
        pytest.approx(6.4657, abs=0.001)
    )


def test_monthly_sums_reconcile_with_channel_by_month_and_filters(novacart):
    """Monthly KPIs must equal channel x month sums under default, channel, and device filters."""
    default_monthly = bq.get_monthly_kpis(novacart, Filters(dataset="novacart"))
    default_ch_monthly = bq.get_channel_monthly(novacart, Filters(dataset="novacart"))
    assert_trace_reexecutes(novacart, default_ch_monthly)

    def assert_reconciles(
        monthly_res: bq.QueryResult,
        ch_monthly_res: bq.QueryResult,
    ) -> None:
        m = monthly_res.frame.set_index("period").sort_index()
        cm = (
            ch_monthly_res.frame.groupby("period")[["sessions", "orders", "revenue", "net_margin"]]
            .sum()
            .sort_index()
        )
        assert list(m.index) == list(cm.index)
        np.testing.assert_array_equal(m["sessions"].to_numpy(), cm["sessions"].to_numpy())
        np.testing.assert_array_equal(m["orders"].to_numpy(), cm["orders"].to_numpy())
        np.testing.assert_allclose(m["revenue"], cm["revenue"], rtol=1e-9)
        np.testing.assert_allclose(m["net_margin"], cm["net_margin"], rtol=1e-9)

    assert_reconciles(default_monthly, default_ch_monthly)
    total_sessions = int(default_monthly.frame["sessions"].sum())

    # Channel filter changes totals and still reconciles across monthly, channel, and daily views.
    ch_filter = Filters(dataset="novacart", channels=["Paid Social", "Email"])
    ch_m = bq.get_monthly_kpis(novacart, ch_filter)
    ch_cm = bq.get_channel_monthly(novacart, ch_filter)
    ch_q = bq.get_channel_funnel(novacart, ch_filter, periods=None)
    ch_d = bq.get_daily_series(novacart, ch_filter, metric="sessions")
    for res in (ch_m, ch_cm, ch_q, ch_d):
        assert_trace_reexecutes(novacart, res)

    assert_reconciles(ch_m, ch_cm)
    ch_sessions = int(ch_m.frame["sessions"].sum())
    assert 0 < ch_sessions < total_sessions
    assert int(ch_d.frame["value"].sum()) == ch_sessions
    assert int(ch_q.frame[ch_q.frame["is_overall"]]["sessions"].sum()) == ch_sessions
    assert set(ch_cm.frame["channel"].unique()) == {"Paid Social", "Email"}

    # Device filter changes totals and still reconciles across monthly, channel, and daily views.
    dev_filter = Filters(dataset="novacart", devices=["mobile"])
    dev_m = bq.get_monthly_kpis(novacart, dev_filter)
    dev_cm = bq.get_channel_monthly(novacart, dev_filter)
    dev_q = bq.get_channel_funnel(novacart, dev_filter, periods=None)
    dev_d = bq.get_daily_series(novacart, dev_filter, metric="sessions")
    for res in (dev_m, dev_cm, dev_q, dev_d):
        assert_trace_reexecutes(novacart, res)

    assert_reconciles(dev_m, dev_cm)
    dev_sessions = int(dev_m.frame["sessions"].sum())
    assert 0 < dev_sessions < total_sessions
    assert int(dev_d.frame["value"].sum()) == dev_sessions
    assert int(dev_q.frame[dev_q.frame["is_overall"]]["sessions"].sum()) == dev_sessions

    # Campaign date filter restricts spend and sessions cleanly (two-sided and one-sided).
    q3_filter = Filters(
        dataset="novacart",
        date_from=dt.date(2026, 7, 1),
        date_to=dt.date(2026, 9, 30),
    )
    camp_q3 = bq.get_campaigns(novacart, q3_filter)
    assert_trace_reexecutes(novacart, camp_q3)
    full_camp = bq.get_campaigns(novacart, Filters(dataset="novacart")).frame
    assert 0 < int(camp_q3.frame["sessions"].sum()) < int(full_camp["sessions"].sum())
    assert camp_q3.frame["spend"].sum() < full_camp["spend"].sum()

    from_only = Filters(dataset="novacart", date_from=dt.date(2026, 8, 1))
    to_only = Filters(dataset="novacart", date_to=dt.date(2026, 6, 30))
    for single_sided in (from_only, to_only):
        c_res = bq.get_campaigns(novacart, single_sided)
        cf_res = bq.get_channel_funnel(novacart, single_sided, periods=None)
        assert_trace_reexecutes(novacart, c_res)
        assert_trace_reexecutes(novacart, cf_res)
        assert not c_res.frame.empty
        assert not cf_res.frame.empty


# --- Daily series & whitelisting ------------------------------------------------------------


def test_daily_series_all_metrics_and_device_split(novacart):
    default_filters = Filters(dataset="novacart")
    for metric in bq.TIMESERIES_METRICS:
        res = bq.get_daily_series(novacart, default_filters, metric=metric)
        assert_trace_reexecutes(novacart, res)
        assert list(res.frame.columns) == ["date", "value"]
        assert len(res.frame) == 365

    # Mobile latency series matches vw_mobile_latency_daily exactly.
    mob_res = bq.get_daily_series(
        novacart,
        Filters(dataset="novacart", devices=["mobile"]),
        metric="checkout_latency_ms",
    )
    assert_trace_reexecutes(novacart, mob_res)
    view_mob = novacart.execute(
        "SELECT date, avg_checkout_latency_ms AS value"
        " FROM vw_mobile_latency_daily WHERE device = 'mobile' ORDER BY date"
    ).df()
    np.testing.assert_allclose(mob_res.frame["value"], view_mob["value"], rtol=1e-9)

    # Device split returns 3 devices x 365 days = 1095 rows.
    split_res = bq.get_daily_series(
        novacart, default_filters, metric="checkout_latency_ms", split_by_device=True
    )
    assert_trace_reexecutes(novacart, split_res)
    assert list(split_res.frame.columns) == ["date", "device", "value"]
    assert len(split_res.frame) == 365 * 3
    assert set(split_res.frame["device"].unique()) == {"desktop", "mobile", "tablet"}

    # Non-whitelisted metric raises ValueError.
    with pytest.raises(ValueError, match="Unsupported timeseries metric"):
        bq.get_daily_series(novacart, default_filters, metric="gross_margin; DROP TABLE x")


# --- Stat Lab cohorts & end-to-end compatibility with stats services ------------------------


def test_statlab_cohorts_and_engines_integration(novacart):
    default_filters = Filters(dataset="novacart")

    # Session & order cohorts with full and subset columns.
    sc_res = bq.get_session_cohort(novacart, default_filters)
    assert_trace_reexecutes(novacart, sc_res)
    assert len(sc_res.frame) == 59000
    assert list(sc_res.frame.columns) == list(bq.SESSION_COHORT_COLUMNS)

    oc_res = bq.get_order_cohort(
        novacart, default_filters, columns=["order_id", "quarter", "gross_revenue", "promo_flag"]
    )
    assert_trace_reexecutes(novacart, oc_res)
    assert len(oc_res.frame) == 7634
    assert list(oc_res.frame.columns) == ["order_id", "quarter", "gross_revenue", "promo_flag"]

    with pytest.raises(ValueError, match="Unsupported session cohort column"):
        bq.get_session_cohort(novacart, default_filters, columns=["session_id", "password"])
    with pytest.raises(ValueError, match="Unsupported order cohort column"):
        bq.get_order_cohort(novacart, default_filters, columns=["order_id", "nonexistent"])

    # Hypothesis frame -> compare_two_groups (T1: Oct vs Nov conversion).
    hyp_res = bq.get_hypothesis_frame(
        novacart,
        default_filters,
        metric="converted",
        group_by="month",
        groups=("2026-10", "2026-11"),
    )
    assert_trace_reexecutes(novacart, hyp_res)
    a = hyp_res.frame.loc[hyp_res.frame["group"] == "2026-10", "value"]
    b = hyp_res.frame.loc[hyp_res.frame["group"] == "2026-11", "value"]
    comp = compare_two_groups(a, b, names=("2026-10", "2026-11"))
    assert comp.test == "two_proportion_z"
    assert comp.p_value == pytest.approx(0.3080, abs=0.002)

    # Multi-group hypothesis (campaign_name, groups=None) excludes unattributed NULL sessions.
    camp_hyp = bq.get_hypothesis_frame(
        novacart, default_filters, metric="converted", group_by="campaign_name"
    )
    assert_trace_reexecutes(novacart, camp_hyp)
    assert camp_hyp.frame["group"].notna().all()
    assert camp_hyp.frame["group"].nunique() == 18

    # Regression frame -> naive_vs_adjusted (T5 confounding reversal).
    reg_res = bq.get_regression_frame(
        novacart,
        default_filters,
        outcome="net_margin",
        predictors=["promo"],
        controls=["tenure_days", "tier"],
        family="ols",
    )
    assert_trace_reexecutes(novacart, reg_res)
    assert len(reg_res.frame) == 7634
    model = naive_vs_adjusted(
        reg_res.frame,
        outcome="net_margin",
        treatment=["promo"],
        controls=["tenure_days", "tier"],
        family="ols",
    )
    naive_promo = next(c for c in model.naive if c.term == "promo")
    adj_promo = next(c for c in model.adjusted if c.term == "promo")
    assert naive_promo.estimate == pytest.approx(6.4657, abs=0.005)
    assert adj_promo.estimate == pytest.approx(-41.413, abs=0.05)

    # Logit regression frame (session-grain).
    logit_res = bq.get_regression_frame(
        novacart,
        Filters(dataset="novacart", date_from=dt.date(2026, 10, 1), date_to=dt.date(2026, 11, 30)),
        outcome="converted",
        predictors=["channel"],
        controls=["device"],
        family="logit",
    )
    assert_trace_reexecutes(novacart, logit_res)
    assert len(logit_res.frame) == 4620 + 4480

    # Distribution frame -> describe & iqr_outliers (T4 Q3 gross_revenue).
    dist_res = bq.get_distribution_frame(
        novacart,
        Filters(dataset="novacart", date_from=dt.date(2026, 7, 1), date_to=dt.date(2026, 9, 30)),
        metric="gross_revenue",
    )
    assert_trace_reexecutes(novacart, dist_res)
    assert len(dist_res.frame) == 1964
    desc = describe(dist_res.frame["value"], trim_pct=5.0)
    assert desc.summary.mean == pytest.approx(150.31, abs=0.01)
    assert desc.summary.median == pytest.approx(89.60, abs=0.01)
    assert desc.summary.skew > 18.0
    outs = iqr_outliers(dist_res.frame["value"], ids=dist_res.frame["id"])
    assert len(outs.outliers) >= 6

    # Whitelist rejections across Stat Lab helpers.
    with pytest.raises(ValueError, match="Unsupported hypothesis metric"):
        bq.get_hypothesis_frame(novacart, default_filters, metric="cogs", group_by="channel")
    with pytest.raises(ValueError, match="Unsupported hypothesis group_by"):
        bq.get_hypothesis_frame(
            novacart, default_filters, metric="converted", group_by="session_id"
        )
    with pytest.raises(ValueError, match="2-element"):
        bq.get_hypothesis_frame(
            novacart, default_filters, metric="converted", group_by="channel", groups=("Email",)
        )
    with pytest.raises(ValueError, match="requires family"):
        bq.get_regression_frame(
            novacart, default_filters, outcome="net_margin", predictors=["promo"], family="logit"
        )
    with pytest.raises(ValueError, match="Unsupported predictor"):
        bq.get_regression_frame(
            novacart, default_filters, outcome="converted", predictors=["promo"], family="logit"
        )
    with pytest.raises(ValueError, match="Unsupported distribution metric"):
        bq.get_distribution_frame(novacart, default_filters, metric="cogs")


# --- Audit queries (sql/03_audit_queries.sql) -----------------------------------------------


def test_audit_queries_run_on_readonly_connection_and_match_traps(strict_readonly_conn):
    names = bq.list_audit_queries()
    assert {
        "promo_share_by_tier",
        "wholesale_quarter_summary",
        "mobile_vs_desktop_latency_daily",
        "promo_confounding_frame",
        "monthly_conversion_audit",
        "campaign_conversion_audit",
    } <= set(names)

    default_filters = Filters(dataset="novacart")
    for name in names:
        res = bq.run_audit_query(strict_readonly_conn, name, default_filters)
        assert_trace_reexecutes(strict_readonly_conn, res)
        assert not res.frame.empty

    # T5 promo share by tier matches DATA_SPEC (~64.37% VIP vs ~6.02% Standard).
    tier_res = bq.get_promo_share_by_tier(strict_readonly_conn, default_filters)
    assert_trace_reexecutes(strict_readonly_conn, tier_res)
    by_tier = tier_res.frame.set_index("tier")
    assert by_tier.loc["VIP", "promo_share_pct"] == pytest.approx(64.3678, abs=0.01)
    assert by_tier.loc["Standard", "promo_share_pct"] == pytest.approx(6.0177, abs=0.01)

    # T4 wholesale quarter summary sees 6 wholesale orders in Q3.
    wh_res = bq.get_wholesale_quarter_summary(strict_readonly_conn, default_filters)
    assert_trace_reexecutes(strict_readonly_conn, wh_res)
    by_q = wh_res.frame.set_index("quarter")
    assert int(by_q.loc["2026-Q3", "wholesale_orders"]) == 6
    assert int(by_q.loc["2026-Q2", "wholesale_orders"]) == 0
    assert by_q.loc["2026-Q3", "mean_all"] > by_q.loc["2026-Q3", "mean_excl_wholesale"]

    # Unknown audit query raises ValueError.
    with pytest.raises(ValueError, match="Unknown audit query"):
        bq.run_audit_query(strict_readonly_conn, "drop_everything", default_filters)


# --- Unknown filters & SQL injection safety -------------------------------------------------


def test_unknown_filter_values_give_empty_frames_not_errors(strict_readonly_conn):
    unknown = Filters(
        dataset="novacart",
        channels=["Smoke Signals"],
        regions=["Atlantis"],
        devices=["smart_fridge"],
        tiers=["Platinum"],
    )
    results = [
        bq.get_monthly_kpis(strict_readonly_conn, unknown),
        bq.get_month_orders(strict_readonly_conn, unknown, ("2026-10", "2026-11")),
        bq.get_daily_series(strict_readonly_conn, unknown, metric="sessions"),
        bq.get_daily_series(
            strict_readonly_conn, unknown, metric="checkout_latency_ms", split_by_device=True
        ),
        bq.get_channel_monthly(strict_readonly_conn, unknown),
        bq.get_channel_funnel(strict_readonly_conn, unknown),
        bq.get_campaigns(strict_readonly_conn, unknown),
        bq.get_aov_quarters(strict_readonly_conn, unknown),
        bq.get_order_values(strict_readonly_conn, unknown),
        bq.get_promo_summary(strict_readonly_conn, unknown),
        bq.get_session_cohort(strict_readonly_conn, unknown),
        bq.get_order_cohort(strict_readonly_conn, unknown),
        bq.get_hypothesis_frame(
            strict_readonly_conn, unknown, metric="converted", group_by="month"
        ),
        bq.get_regression_frame(
            strict_readonly_conn,
            unknown,
            outcome="net_margin",
            predictors=["promo"],
            controls=["tier"],
            family="ols",
        ),
        bq.get_distribution_frame(strict_readonly_conn, unknown, metric="gross_revenue"),
        *[
            bq.run_audit_query(strict_readonly_conn, name, unknown)
            for name in bq.list_audit_queries()
        ],
    ]
    for res in results:
        assert res.frame.empty
        assert_trace_reexecutes(strict_readonly_conn, res)


def test_sql_injection_in_filter_values_treated_as_data(strict_readonly_conn):
    payloads = [
        "Email' OR '1'='1",
        "mobile'; DROP TABLE fact_sessions; --",
        "' UNION SELECT * FROM dim_customers --",
    ]
    injected = Filters(
        dataset="novacart",
        channels=[payloads[0]],
        devices=[payloads[1]],
        regions=[payloads[2]],
    )
    for res in (
        bq.get_monthly_kpis(strict_readonly_conn, injected),
        bq.get_channel_funnel(strict_readonly_conn, injected),
        bq.get_campaigns(strict_readonly_conn, injected),
        bq.get_promo_summary(strict_readonly_conn, injected),
        bq.get_hypothesis_frame(
            strict_readonly_conn,
            Filters(dataset="novacart"),
            metric="converted",
            group_by="channel",
            groups=(payloads[0], payloads[2]),
        ),
        bq.run_audit_query(strict_readonly_conn, "promo_share_by_tier", injected),
    ):
        assert res.frame.empty
        assert_trace_reexecutes(strict_readonly_conn, res)
        # Ensure payload appears in bound params, never interpolated into SQL text.
        trace_entry = res.trace[0]
        assert any(p in trace_entry["params"] for p in payloads)
        for payload in payloads:
            assert payload not in trace_entry["sql"]

    # Database remains completely intact.
    counts = dict(
        zip(
            *bq.get_dataset_row_counts(strict_readonly_conn)
            .frame[["table_name", "row_count"]]
            .to_dict("list")
            .values(),
            strict=True,
        )
    )
    assert counts["fact_sessions"] == 59000
    assert counts["fact_orders"] == 7634


# --- Campaign spend survives windows with no sessions (W7a) ---------------------------------

ONE_DAY = {"date_from": "2026-08-01", "date_to": "2026-08-01"}


def test_campaign_economics_keeps_spend_of_campaigns_with_no_sessions_in_the_window(novacart):
    """A day with 12 sessions across 9 campaigns still carries every campaign's spend: 31st of
    each monthly spend (August is 31 days): 5,257 / 31 = 169.58, where the INNER JOIN kept only
    the 9 campaigns that had a session (87.65)."""
    result = bq.get_campaign_economics_summary(novacart, ONE_DAY)
    frame = result.frame
    assert len(frame) == 18
    assert frame["spend"].sum() == pytest.approx(5257.0 / 31.0)
    assert frame.loc[frame["sessions"] > 0, "spend"].sum() == pytest.approx(87.65, abs=0.01)
    idle = frame[frame["sessions"] == 0]
    assert len(idle) == 9
    assert (idle[["orders", "revenue", "net_margin"]] == 0).all().all()
    assert (idle["spend"] > 0).all()
    # Same sessions, orders and revenue as before: only zero rows were added.
    assert frame["sessions"].sum() == 12
    assert_trace_reexecutes(novacart, result)


def test_campaign_economics_idle_spend_follows_channel_filters_and_not_slices(novacart):
    email = bq.get_campaign_economics_summary(novacart, {**ONE_DAY, "channels": ["Email"]}).frame
    assert set(email["channel"]) == {"Email"} and len(email) == 4
    assert email["spend"].sum() == pytest.approx((145 + 115 + 98 + 122) / 31.0)
    # Spend cannot be split by region, so a region slice keeps only campaigns with sessions.
    sliced = bq.get_campaign_economics_summary(novacart, {**ONE_DAY, "regions": ["West"]}).frame
    assert 0 < len(sliced) < 18 and (sliced["sessions"] > 0).all()
    # Outside every campaign's dates there is nothing to carry.
    assert bq.get_campaign_economics_summary(novacart, {"date_from": "2026-12-01"}).frame.empty


def test_campaign_leaderboard_includes_idle_spend_only_on_request(novacart):
    default = bq.get_campaigns(novacart, ONE_DAY)
    assert len(default.frame) == 9 and (default.frame["sessions"] > 0).all()
    idle = bq.get_campaigns(novacart, ONE_DAY, include_idle=True)
    assert len(idle.frame) == 18
    zero = idle.frame[idle.frame["sessions"] == 0]
    assert len(zero) == 9
    assert (zero[["orders", "revenue"]] == 0).all().all()
    assert zero["conversion_pct"].isna().all()  # no sessions: no rate, not 0%
    assert (zero["roi"] == -1.0).all()  # spent, earned nothing
    # The sessions side is untouched.
    seen = idle.frame[idle.frame["sessions"] > 0].set_index("campaign_id")
    kept = default.frame.set_index("campaign_id")
    assert seen.sort_index()[["sessions", "orders", "spend"]].equals(
        kept.sort_index()[["sessions", "orders", "spend"]]
    )
    assert_trace_reexecutes(novacart, idle)
    # Channel filters apply to the campaign's own channel; slices drop the idle rows.
    paid = bq.get_campaigns(novacart, {**ONE_DAY, "channels": ["Referral"]}, include_idle=True)
    assert set(paid.frame["channel"]) == {"Referral"}
    sliced = bq.get_campaigns(novacart, {**ONE_DAY, "regions": ["West"]}, include_idle=True)
    assert 0 < len(sliced.frame) < 18 and (sliced.frame["sessions"] > 0).all()
