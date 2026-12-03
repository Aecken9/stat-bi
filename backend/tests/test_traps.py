"""Acceptance tests for the planted traps T1-T6 (docs/contracts/DATA_SPEC.md).

Every statistic is computed here, from the semantic views, with scipy/statsmodels. Nothing is
imported from `app.services`, and the generator's own measured values are ignored.

VIEW_COLUMNS follows DATA_SPEC "Columns the acceptance tests read", and the operational choices
follow "How the tests read the table".

Run with `uv run pytest -q tests/test_traps.py -rA` to see the measured values.
"""

import hashlib
from collections.abc import Callable
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd
import pytest
from scipy import optimize, special, stats
from statsmodels.formula.api import ols
from statsmodels.stats.multitest import multipletests
from statsmodels.stats.outliers_influence import variance_inflation_factor
from statsmodels.stats.proportion import proportions_ztest
from statsmodels.tsa.seasonal import STL

pytestmark = pytest.mark.traps

VIEW_COLUMNS = {
    "vw_monthly_kpis": {"month", "sessions", "orders"},
    "vw_channel_funnel": {"channel", "month", "sessions", "orders", "spend"},
    "vw_campaign_performance": {"campaign_id", "sessions", "orders"},
    "vw_order_values": {
        "order_id",
        "customer_id",
        "order_ts",
        "gross_revenue",
        "net_margin",
        "promo_code",
        "is_wholesale",
    },
    "vw_customer_ltv": {"customer_id", "tier", "tenure_days", "lifetime_revenue"},
    "vw_mobile_latency_daily": {"date", "device", "avg_checkout_latency_ms"},
}
# vw_daily_kpis is in the DATA_SPEC minimum set, though no trap reads it.
REQUIRED_VIEWS = set(VIEW_COLUMNS) | {"vw_daily_kpis"}
DATE_COLUMNS = (
    ("vw_monthly_kpis", "month"),
    ("vw_channel_funnel", "month"),
    ("vw_mobile_latency_daily", "date"),
)
# DATA_SPEC "Global": these within 5%; campaigns and regions exactly.
APPROXIMATE_SIZES = {
    "fact_sessions": 60_000,
    "fact_orders": 7_500,
    "dim_customers": 4_500,
    "dim_products": 120,
}
BASE_TABLES = {"dim_customers", "dim_campaigns", "dim_products", "fact_sessions", "fact_orders"}

CHANNELS = {"Organic Search", "Paid Search", "Paid Social", "Email", "Referral", "Direct"}
Q2 = ("2026-04", "2026-05", "2026-06")
Q3 = ("2026-07", "2026-08", "2026-09")
DAYS = pd.date_range("2025-12-01", "2026-11-30", freq="D")
MONTH_STARTS = pd.date_range("2025-12-01", "2026-11-01", freq="MS")

# T3: bounds on the prior concentration κ = α + β.
KAPPA_BOUNDS = (1e-2, 1e6)

# T6 step search: a step is looked for at least EDGE_DAYS from either end of the year and at least
# GAP_DAYS (one weekly cycle) from a step already found. A further step of NOT_A_SHIFT or more,
# relative to the level before it, counts as a level shift (half of the smallest planted +15%).
EDGE_DAYS = 21
GAP_DAYS = 7
NOT_A_SHIFT = 0.075


def query(conn: duckdb.DuckDBPyConnection, sql: str) -> pd.DataFrame:
    return conn.execute(sql).df()


def months(column: pd.Series) -> pd.Series:
    """'YYYY-MM' labels for a date or timestamp column."""
    return pd.to_datetime(column).dt.strftime("%Y-%m")


def order_values(conn: duckdb.DuckDBPyConnection) -> pd.DataFrame:
    orders = query(
        conn,
        "SELECT order_id, customer_id, order_ts, gross_revenue, net_margin, promo_code,"
        " is_wholesale FROM vw_order_values ORDER BY order_id",
    )
    assert orders["order_id"].is_unique, "vw_order_values must have one row per order"
    assert (
        orders[["customer_id", "order_ts", "gross_revenue", "net_margin", "is_wholesale"]]
        .notna()
        .all(axis=None)
    )
    return orders.astype({"gross_revenue": float, "net_margin": float, "is_wholesale": bool})


def table_checksums(path: Path) -> dict[str, tuple[int, str]]:
    """(row count, SHA-256 of the rows in stored order) for every base table."""
    conn = duckdb.connect(str(path), read_only=True)
    try:
        names = [
            row[0]
            for row in conn.execute(
                "SELECT table_name FROM information_schema.tables"
                " WHERE table_type = 'BASE TABLE' ORDER BY table_name"
            ).fetchall()
        ]
        checksums = {}
        for name in names:
            cursor = conn.execute(f'SELECT * FROM "{name}" ORDER BY rowid')
            digest = hashlib.sha256(repr([column[0] for column in cursor.description]).encode())
            count = 0
            while batch := cursor.fetchmany(10_000):
                count += len(batch)
                for row in batch:
                    digest.update(repr(row).encode())
            checksums[name] = (count, digest.hexdigest())
        return checksums
    finally:
        conn.close()


# --- Interface and determinism --------------------------------------------------------------


def test_views_expose_the_columns_the_traps_read(novacart):
    """DATA_SPEC "Semantic views": "Every `vw_*` object is a real view in schema `main`." The
    columns are those of "Columns the acceptance tests read (views may have more)", where
    "`month` and `date` are DATE".
    """
    objects = query(
        novacart, "SELECT table_schema, table_name, table_type FROM information_schema.tables"
    )
    named = objects[objects["table_name"].str.lower().str.startswith("vw_")]
    impostors = named[(named["table_schema"] != "main") | (named["table_type"] != "VIEW")]
    assert impostors.empty, f"not views in schema main: {impostors.to_dict('records')}"
    absent = REQUIRED_VIEWS - set(named["table_name"].str.lower())
    assert not absent, f"missing views: {sorted(absent)}"

    found = query(
        novacart,
        "SELECT lower(table_name) AS view, lower(column_name) AS name, data_type"
        " FROM information_schema.columns WHERE table_schema = 'main'",
    )
    types = {(row.view, row.name): row.data_type for row in found.itertuples()}
    missing = [
        f"{view}.{column}"
        for view, columns in VIEW_COLUMNS.items()
        for column in sorted(columns)
        if (view, column) not in types
    ]
    assert not missing, f"missing columns: {missing}"
    not_dates = {f"{v}.{c}": types[v, c] for v, c in DATE_COLUMNS if types[v, c] != "DATE"}
    assert not not_dates, f"columns that must be DATE: {not_dates}"


def assert_one_row_per(conn: duckdb.DuckDBPyConnection, view: str, key: str, table: str) -> None:
    """`view` has exactly the keys of `table`, each once. Arguments are constants, not input."""
    in_view = conn.execute(f"SELECT {key} FROM {view} ORDER BY {key}").fetchall()
    in_table = conn.execute(f"SELECT {key} FROM {table} ORDER BY {key}").fetchall()
    assert in_view == in_table, (
        f"{view} must have one row per {key} of {table}: {len(in_view)} vs {len(in_table)} rows"
    )


def test_view_rows_match_data_spec(novacart):
    """DATA_SPEC "Columns the acceptance tests read": one row per month, per channel × month, per
    campaign, per order and per customer; latency "one per day, all 365 days, at least `mobile`
    and `desktop`". "Quarterly sessions and orders in `vw_channel_funnel` sum exactly to
    `vw_monthly_kpis`, so both views assign each order to the same month." "`spend` is never null:
    the `monthly_spend` of that channel's campaigns active in the month, 0 if none."
    "`tenure_days` is measured to the fixed date `2026-11-30`, never `CURRENT_DATE`."

    A campaign is active in a month if its start_date..end_date range touches that month.
    """
    assert_one_row_per(novacart, "vw_campaign_performance", "campaign_id", "dim_campaigns")
    assert_one_row_per(novacart, "vw_order_values", "order_id", "fact_orders")
    assert_one_row_per(novacart, "vw_customer_ltv", "customer_id", "dim_customers")

    kpis = query(novacart, "SELECT month, sessions, orders FROM vw_monthly_kpis ORDER BY month")
    assert pd.DatetimeIndex(pd.to_datetime(kpis["month"])).equals(MONTH_STARTS), (
        "vw_monthly_kpis must have one row per month, dated its first day"
    )

    funnel = query(novacart, "SELECT channel, month, sessions, orders FROM vw_channel_funnel")
    funnel["month"] = pd.to_datetime(funnel["month"])
    assert not funnel.duplicated(["channel", "month"]).any(), "repeated channel x month rows"
    cells = set(zip(funnel["channel"], funnel["month"], strict=True))
    assert cells == {(channel, month) for channel in CHANNELS for month in MONTH_STARTS}
    by_month = funnel.groupby("month")[["sessions", "orders"]].sum().sort_index()
    # Month by month, which implies the quarterly sums.
    assert np.array_equal(by_month.to_numpy(), kpis[["sessions", "orders"]].to_numpy()), (
        "monthly sessions or orders differ between vw_channel_funnel and vw_monthly_kpis"
    )

    wrong_spend = query(
        novacart,
        "SELECT f.channel, f.month, f.spend, coalesce(sum(c.monthly_spend), 0) AS expected"
        " FROM vw_channel_funnel AS f LEFT JOIN dim_campaigns AS c"
        " ON c.channel = f.channel AND c.start_date <= last_day(f.month)"
        " AND c.end_date >= f.month"
        " GROUP BY f.channel, f.month, f.spend"
        " HAVING f.spend IS NULL OR abs(f.spend - expected) > 0.005",
    )
    assert wrong_spend.empty, f"wrong spend:\n{wrong_spend.head(10)}"

    (wrong_tenure,) = novacart.execute(
        "SELECT count(*) FROM vw_customer_ltv AS v JOIN dim_customers AS d USING (customer_id)"
        " WHERE v.tenure_days IS DISTINCT FROM date_diff('day', d.signup_date, DATE '2026-11-30')"
    ).fetchone()
    assert wrong_tenure == 0, (
        f"{wrong_tenure} customers with tenure_days not measured to 2026-11-30"
    )

    latency = query(novacart, "SELECT date, device FROM vw_mobile_latency_daily")
    assert not latency.duplicated().any(), "repeated date x device rows"
    for device in ("mobile", "desktop"):
        latency_series(novacart, device)  # asserts all 365 days, none null


def test_dataset_sizes(novacart):
    """DATA_SPEC "Global": "Sizes (±5%): sessions ≈ 60,000 · orders ≈ 7,500 · customers ≈ 4,500
    · campaigns = 18 · regions = 6 · products ≈ 120."
    """
    counts = {
        table: novacart.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
        for table in [*APPROXIMATE_SIZES, "dim_campaigns"]
    }
    (regions,) = novacart.execute("SELECT count(DISTINCT region) FROM dim_customers").fetchone()
    print("sizes " + ", ".join(f"{t} {n:,}" for t, n in counts.items()) + f", regions {regions}")

    for table, target in APPROXIMATE_SIZES.items():
        assert counts[table] == pytest.approx(target, rel=0.05), table
    assert counts["dim_campaigns"] == 18
    assert regions == 6


def test_same_seed_builds_identical_tables(
    novacart_path: Path,
    build_novacart: Callable[[], Path],
    build_novacart_in_new_process: Callable[[], Path],
):
    """DATA_SPEC "Global": "Seed: `SEED = 20261203`, via `numpy.random.default_rng(SEED)`. Same
    seed ⇒ identical table contents (the `.duckdb` file bytes may differ: DuckDB writes a per-file
    header)."

    Compares the session's build with a second build in this process and a third in a new one.
    """
    first = table_checksums(novacart_path)
    again = table_checksums(build_novacart())
    new_process = table_checksums(build_novacart_in_new_process())
    for name, (count, digest) in first.items():
        print(f"determinism {name}: rows={count} sha256={digest[:16]}")

    assert BASE_TABLES <= set(first), f"missing base tables: {BASE_TABLES - set(first)}"
    assert all(first[name][0] > 0 for name in BASE_TABLES)
    assert again == first, "a second build in the same process differs"
    assert new_process == first, "a build in a new process differs"


# --- T1 -------------------------------------------------------------------------------------


def test_t1_phantom_crisis(novacart):
    """DATA_SPEC T1 | Phantom Crisis | "Conversion 2026-11 vs 2026-10: relative drop between 4%
    and 8%; two-proportion z-test **p > 0.25**"
    """
    kpis = query(novacart, "SELECT month, sessions, orders FROM vw_monthly_kpis")
    kpis.index = months(kpis["month"])
    assert kpis.index.is_unique, "vw_monthly_kpis must have one row per month"
    pair = kpis.loc[["2026-10", "2026-11"]]
    sessions = pair["sessions"].to_numpy(dtype=float)
    orders = pair["orders"].to_numpy(dtype=float)
    october, november = orders / sessions
    drop = 1 - november / october
    z, p_value = proportions_ztest(orders[::-1], sessions[::-1])  # pooled, two-sided
    print(
        f"T1 Oct {orders[0]:.0f}/{sessions[0]:.0f} = {october:.4%},"
        f" Nov {orders[1]:.0f}/{sessions[1]:.0f} = {november:.4%},"
        f" relative drop {drop:.2%}, z = {z:.3f}, p = {p_value:.4f}"
    )

    assert 0.04 <= drop <= 0.08
    assert p_value > 0.25


# --- T2 -------------------------------------------------------------------------------------


def test_t2_simpsons_paradox(novacart):
    """DATA_SPEC T2 | Simpson's Paradox | "Overall conversion Q3 2026 < Q2 2026, **and**
    conversion rate rises Q2→Q3 in **all 6** channels; Paid Social session share rises ≥ 8 pp;
    total campaign spend Q3 > Q2; Kitagawa mix effect < 0 and rate effect > 0"

    Kitagawa (two-factor, symmetric): rate effect = Σ (r3 − r2)(s2 + s3)/2 and
    mix effect = Σ (s3 − s2)(r2 + r3)/2, with r = channel conversion and s = session share.
    """
    funnel = query(
        novacart, "SELECT channel, month, sessions, orders, spend FROM vw_channel_funnel"
    )
    # A fan-out join onto campaigns would double-count sessions and spend.
    assert not funnel.duplicated(["channel", "month"]).any(), "repeated channel x month rows"
    funnel["month"] = months(funnel["month"])
    funnel = funnel.astype({"sessions": float, "orders": float, "spend": float})
    kpis = query(novacart, "SELECT month, sessions, orders FROM vw_monthly_kpis")
    kpis["month"] = months(kpis["month"])

    quarters = {}
    overall = {}
    for name, window in (("q2", Q2), ("q3", Q3)):
        rows = funnel[funnel["month"].isin(window)]
        quarters[name] = rows.groupby("channel")[["sessions", "orders", "spend"]].sum()
        totals = kpis[kpis["month"].isin(window)][["sessions", "orders"]].sum()
        # The headline rate and the channel decomposition must describe the same sessions.
        assert rows["sessions"].sum() == totals["sessions"]
        assert rows["orders"].sum() == totals["orders"]
        overall[name] = totals["orders"] / totals["sessions"]
    q2, q3 = quarters["q2"], quarters["q3"]
    assert set(q2.index) == set(q3.index) == CHANNELS

    r2, r3 = q2["orders"] / q2["sessions"], q3["orders"] / q3["sessions"]
    s2, s3 = q2["sessions"] / q2["sessions"].sum(), q3["sessions"] / q3["sessions"].sum()
    rate_effect = float(((r3 - r2) * (s2 + s3) / 2).sum())
    mix_effect = float(((s3 - s2) * (r2 + r3) / 2).sum())
    share_rise = s3["Paid Social"] - s2["Paid Social"]
    spend2, spend3 = q2["spend"].sum(), q3["spend"].sum()
    print(f"T2 overall Q2 {overall['q2']:.4%}, Q3 {overall['q3']:.4%}")
    for channel in sorted(CHANNELS):
        print(
            f"T2 {channel}: Q2 {r2[channel]:.4%} (share {s2[channel]:.2%}),"
            f" Q3 {r3[channel]:.4%} (share {s3[channel]:.2%})"
        )
    print(
        f"T2 Paid Social share rise {100 * share_rise:.2f} pp, spend Q2 {spend2:,.2f},"
        f" Q3 {spend3:,.2f}, rate effect {100 * rate_effect:+.3f} pp,"
        f" mix effect {100 * mix_effect:+.3f} pp"
    )

    assert overall["q3"] < overall["q2"]
    assert (r3 > r2).all(), f"channels that did not improve: {list(r2.index[r3 <= r2])}"
    assert share_rise >= 0.08
    assert spend3 > spend2
    assert rate_effect + mix_effect == pytest.approx(overall["q3"] - overall["q2"], abs=1e-12)
    assert mix_effect < 0
    assert rate_effect > 0


# --- T3 -------------------------------------------------------------------------------------


def fit_beta_binomial(successes: np.ndarray, trials: np.ndarray) -> tuple[float, float]:
    """Empirical-Bayes prior Beta(α, β): maximum likelihood on the beta-binomial marginal.

    Searched over logit(μ) and log(κ), with μ = α/(α+β) and κ = α+β. Up to a constant, one
    campaign's log likelihood is Σ_{i<k} log(μ + i/κ) + Σ_{i<n−k} log(1 − μ + i/κ)
    − Σ_{i<n} log(1 + i/κ). Unlike a difference of log-beta functions, this form stays smooth at
    large κ. κ is bounded to KAPPA_BOUNDS; the likelihood is flat towards infinity when the
    campaigns are no more spread than binomial.
    """
    i = np.arange(trials.max())
    # How many campaigns contribute term i of each sum.
    hits = (successes[:, None] > i).sum(axis=0)
    misses = ((trials - successes)[:, None] > i).sum(axis=0)
    all_trials = (trials[:, None] > i).sum(axis=0)

    def negative_log_likelihood(theta: np.ndarray) -> float:
        mean, rest = special.expit(theta[0]), special.expit(-theta[0])
        step = i * np.exp(-theta[1])
        return -float(
            hits @ np.log(mean + step) + misses @ np.log(rest + step) - all_trials @ np.log1p(step)
        )

    pooled = successes.sum() / trials.sum()
    fits = [
        optimize.minimize(
            negative_log_likelihood,
            x0=[special.logit(pooled), np.log(start)],
            method="Nelder-Mead",
            bounds=[(-10, 10), tuple(np.log(KAPPA_BOUNDS))],
            options={"xatol": 1e-8, "fatol": 1e-9, "maxiter": 5_000},
        )
        for start in (10, 100, 1_000)
    ]
    best = min((fit for fit in fits if fit.success), key=lambda fit: fit.fun, default=None)
    assert best is not None and best.fun <= min(fit.fun for fit in fits) + 1e-6, "no converged fit"
    mean, concentration = special.expit(best.x[0]), np.exp(best.x[1])
    return mean * concentration, (1 - mean) * concentration


def test_t3_small_sample_mirage(novacart):
    """DATA_SPEC T3 | Small-Sample Mirage | "One campaign with 14 ≤ n_sessions ≤ 22 has the
    **highest raw conversion** of the 18; after Beta-Binomial EB shrinkage it ranks between 6th and
    13th; two-sided exact binomial test of each campaign vs. the pooled rate (conversions /
    sessions over the 18 campaigns), BH-FDR at q = 0.05 ⇒ **0 of 18** significant"

    "How the tests read the table": "Beta(α, β) fitted by maximum likelihood on the beta-binomial
    marginal of the 18 campaigns, with κ = α + β bounded to [1e-2, 1e6] and a cancellation-safe
    log-likelihood; shrunk rate = (α + k) / (α + β + n)."
    """
    campaigns = query(
        novacart,
        "SELECT campaign_id, sessions, orders FROM vw_campaign_performance ORDER BY campaign_id",
    )
    assert len(campaigns) == 18
    assert campaigns["campaign_id"].is_unique
    n = campaigns["sessions"].to_numpy(dtype=int)
    k = campaigns["orders"].to_numpy(dtype=int)
    assert (n > 0).all() and (k <= n).all()

    raw = k / n
    top = int(np.argmax(raw))
    alpha, beta = fit_beta_binomial(k, n)
    shrunk = (alpha + k) / (alpha + beta + n)
    shrunk_rank = int((shrunk > shrunk[top]).sum()) + 1
    pooled = k.sum() / n.sum()
    p_values = [
        stats.binomtest(int(a), int(b), pooled, alternative="two-sided").pvalue
        for a, b in zip(k, n, strict=True)
    ]
    significant, q_values, _, _ = multipletests(p_values, alpha=0.05, method="fdr_bh")
    for i, campaign_id in enumerate(campaigns["campaign_id"]):
        print(
            f"T3 campaign {campaign_id}: {k[i]}/{n[i]} = {raw[i]:.3%},"
            f" shrunk {shrunk[i]:.3%}, p = {p_values[i]:.4g}, q = {q_values[i]:.4g}"
        )
    print(
        f"T3 top campaign {campaigns['campaign_id'].iloc[top]}: n = {n[top]}, raw {raw[top]:.3%}"
        f" -> shrunk {shrunk[top]:.3%} (rank {shrunk_rank}), pooled {pooled:.3%},"
        f" prior alpha = {alpha:.2f}, beta = {beta:.2f},"
        f" significant after BH: {significant.sum()}, min q = {q_values.min():.4f}"
    )

    assert (raw == raw[top]).sum() == 1, "the highest raw conversion must not be a tie"
    assert 14 <= n[top] <= 22
    assert 6 <= shrunk_rank <= 13
    assert significant.sum() == 0


# --- T4 -------------------------------------------------------------------------------------


def test_t4_whale_skew(novacart):
    """DATA_SPEC T4 | Whale Skew | "Q3 vs Q2: mean AOV +15% to +21%; median AOV −2% to −6%;
    exactly 6 orders from `is_wholesale` customers in Q3; Q3 order-value skewness γ₁ > 3"

    "How the tests read the table": "order value = `gross_revenue`." γ₁ is the moment coefficient
    m3 / m2^1.5.
    """
    orders = order_values(novacart)
    month = months(orders["order_ts"])
    q2, q3 = orders[month.isin(Q2)], orders[month.isin(Q3)]
    values2, values3 = q2["gross_revenue"].to_numpy(), q3["gross_revenue"].to_numpy()
    mean_change = values3.mean() / values2.mean() - 1
    median_change = np.median(values3) / np.median(values2) - 1
    wholesale = int(q3["is_wholesale"].sum())
    skewness = stats.skew(values3)
    print(
        f"T4 Q2 n = {len(values2)}, mean {values2.mean():.2f}, median {np.median(values2):.2f};"
        f" Q3 n = {len(values3)}, mean {values3.mean():.2f}, median {np.median(values3):.2f}"
    )
    print(
        f"T4 mean AOV {mean_change:+.2%}, median AOV {median_change:+.2%},"
        f" Q3 wholesale orders {wholesale} (all periods {int(orders['is_wholesale'].sum())}),"
        f" Q3 skew {skewness:.2f}"
    )

    assert 0.15 <= mean_change <= 0.21
    assert -0.06 <= median_change <= -0.02
    assert wholesale == 6
    assert skewness > 3


# --- T5 -------------------------------------------------------------------------------------


def test_t5_confounded_promo(novacart):
    """DATA_SPEC T5 | Confounded Promo | "Naive: mean customer LTV of `SAVE20` users > non-users.
    OLS `net_margin ~ promo + tenure_days + C(tier)`: promo coef **< 0** with p < 0.05; promo share
    among VIP ≥ 3× among Standard; all VIFs < 5"

    "How the tests read the table": "a `SAVE20` user has at least one `SAVE20` order; the naive
    LTV comparison covers purchasers only; the OLS and the promo share by tier are per order."
    """
    orders = order_values(novacart)
    customers = query(
        novacart, "SELECT customer_id, tier, tenure_days, lifetime_revenue FROM vw_customer_ltv"
    )
    assert customers["customer_id"].is_unique, "vw_customer_ltv must have one row per customer"
    orders["promo"] = orders["promo_code"].eq("SAVE20").fillna(False).astype(int)
    frame = orders.merge(customers, on="customer_id", how="left", validate="many_to_one")
    assert frame[["tier", "tenure_days", "lifetime_revenue"]].notna().all(axis=None)
    frame = frame.astype({"tenure_days": float, "lifetime_revenue": float})

    buyers = frame.groupby("customer_id").agg(
        used_promo=("promo", "max"), ltv=("lifetime_revenue", "first")
    )
    ltv_promo = buyers.loc[buyers["used_promo"] == 1, "ltv"].mean()
    ltv_other = buyers.loc[buyers["used_promo"] == 0, "ltv"].mean()
    naive = ols("net_margin ~ promo", data=frame).fit()
    model = ols("net_margin ~ promo + tenure_days + C(tier)", data=frame).fit()
    design, terms = model.model.exog, model.model.exog_names
    vifs = {
        term: variance_inflation_factor(design, i)
        for i, term in enumerate(terms)
        if term != "Intercept"
    }
    share = frame.groupby("tier")["promo"].mean()
    print(
        f"T5 LTV SAVE20 users {ltv_promo:.2f} vs others {ltv_other:.2f};"
        f" naive promo coef {naive.params['promo']:+.2f} (p = {naive.pvalues['promo']:.3g})"
    )
    print(
        f"T5 adjusted promo coef {model.params['promo']:+.2f} (p = {model.pvalues['promo']:.3g},"
        f" n = {int(model.nobs)}), promo share VIP {share['VIP']:.2%} vs Standard"
        f" {share['Standard']:.2%}, VIF " + ", ".join(f"{t} {v:.2f}" for t, v in vifs.items())
    )

    assert ltv_promo > ltv_other
    assert model.params["promo"] < 0
    assert model.pvalues["promo"] < 0.05
    assert share["VIP"] > 0
    assert share["VIP"] >= 3 * share["Standard"]
    assert max(vifs.values()) < 5


# --- T6 -------------------------------------------------------------------------------------


def latency_series(conn: duckdb.DuckDBPyConnection, device: str) -> pd.Series:
    rows = conn.execute(
        "SELECT date, avg_checkout_latency_ms AS latency FROM vw_mobile_latency_daily"
        " WHERE device = ? ORDER BY date",
        [device],
    ).df()
    series = pd.Series(
        rows["latency"].to_numpy(dtype=float), index=pd.DatetimeIndex(pd.to_datetime(rows["date"]))
    )
    assert series.index.equals(DAYS), f"{device}: expected one row per day, got {len(series)}"
    assert series.notna().all()
    return series


def best_level_shift(series: pd.Series, known: tuple[int, ...] = ()) -> tuple[int, float]:
    """Least-squares search for one more step, on top of day-of-week effects, a linear trend and
    the `known` steps.

    Returns (index of the first day of the new level, signed step size).
    """
    t = np.arange(len(series))
    values = series.to_numpy()
    weekday = pd.get_dummies(series.index.day_of_week).to_numpy(dtype=float)
    base = np.column_stack([weekday, t / len(t)] + [(t >= split).astype(float) for split in known])
    best: tuple[float, int, float] | None = None
    for split in range(EDGE_DAYS, len(series) - EDGE_DAYS + 1):
        if any(abs(split - other) < GAP_DAYS for other in known):
            continue
        design = np.column_stack([base, (t >= split).astype(float)])
        coef = np.linalg.lstsq(design, values, rcond=None)[0]
        sse = float(((values - design @ coef) ** 2).sum())
        if best is None or sse < best[0]:
            best = (sse, split, float(coef[-1]))
    assert best is not None
    return best[1], best[2]


def test_t6_mobile_latency_changepoint(novacart):
    """DATA_SPEC T6 | Mobile latency changepoint | "`vw_mobile_latency_daily` has a single level
    shift of +15% to +30% on a date in 2026-08 (±7 days); desktop has none; CUSUM on the residuals
    of a **non-robust** STL (`period=7, robust=False`) finds it within ±7 days"

    "How the tests read the table": STL has "the default seasonal window (7)". "The reference step
    is a least-squares fit with day-of-week effects and a linear trend, sized relative to the mean
    before it. CUSUM dates the new level from the day after |S_t| peaks. "Single" and "none" mean
    no further mobile step and no desktop step of 7.5% or more (searched at least 21 days from the
    year's ends and 7 days from the first step); a further mobile step is sized against the mean
    before the first step." Here S_t = Σ_{i≤t} (e_i − ē).
    """
    mobile = latency_series(novacart, "mobile")
    desktop = latency_series(novacart, "desktop")

    # Caveat: each search fits one edge, so a short bump that reverts is diluted and can pass the
    # "single" and "none" checks.
    split, step = best_level_shift(mobile)
    when = mobile.index[split]
    relative = step / mobile.iloc[:split].mean()
    _, second_step = best_level_shift(mobile, known=(split,))
    second = second_step / mobile.iloc[:split].mean()
    desktop_split, desktop_step = best_level_shift(desktop)
    desktop_relative = desktop_step / desktop.iloc[:desktop_split].mean()

    resid = STL(mobile, period=7, robust=False).fit().resid.to_numpy()  # seasonal window: 7
    cusum = np.cumsum(resid - resid.mean())
    detected = int(np.argmax(np.abs(cusum))) + 1
    error_days = detected - split
    print(
        f"T6 mobile step on {when.date()}: {step:+.1f} ms ({relative:+.2%}),"
        f" best further step {second:+.2%}; desktop best step {desktop_relative:+.2%}"
        f" on {desktop.index[desktop_split].date()}"
    )
    print(
        f"T6 STL(non-robust) residual CUSUM changepoint {mobile.index[0].date()} + {detected} d ="
        f" {(mobile.index[0] + pd.Timedelta(days=detected)).date()} ({error_days:+d} d from step)"
    )

    assert pd.Timestamp("2026-07-25") <= when <= pd.Timestamp("2026-09-07")
    assert 0.15 <= relative <= 0.30
    assert abs(second) < NOT_A_SHIFT
    assert abs(desktop_relative) < NOT_A_SHIFT
    assert abs(error_days) <= 7
