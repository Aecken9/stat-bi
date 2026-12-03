"""Deterministic NovaCart synthetic dataset generator with 6 planted statistical traps.

Spec: docs/contracts/DATA_SPEC.md
Acceptance tests: backend/tests/test_traps.py

Run directly via:
    cd backend && uv run python -m app.db.seed_novacart
"""

from __future__ import annotations

import time
from datetime import date
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd
from scipy import optimize, special, stats
from statsmodels.formula.api import ols
from statsmodels.stats.multitest import multipletests
from statsmodels.stats.outliers_influence import variance_inflation_factor
from statsmodels.stats.proportion import proportions_ztest
from statsmodels.tsa.seasonal import STL

from app.db.database import NOVACART_DATASET, dataset_path

SEED = 20261203
REPO_ROOT = Path(__file__).resolve().parents[3]
SQL_DIR = REPO_ROOT / "sql"

START_DATE = date(2025, 12, 1)
END_DATE = date(2026, 11, 30)
TENURE_REF_DATE = date(2026, 11, 30)
CHANGEPOINT_DATE = pd.Timestamp("2026-08-12")

REGIONS = ("Northeast", "Southeast", "Midwest", "Southwest", "West", "Pacific NW")
REGION_WEIGHTS = np.array([0.22, 0.18, 0.16, 0.14, 0.18, 0.12])

CHANNELS = ("Organic Search", "Paid Search", "Paid Social", "Email", "Referral", "Direct")
BASE_CHANNEL_WEIGHTS = np.array([0.26, 0.19, 0.11, 0.17, 0.12, 0.15])
Q3_CHANNEL_WEIGHTS = np.array([0.220, 0.160, 0.255, 0.145, 0.095, 0.125])

BASE_CHANNEL_RATES: dict[str, float] = {
    "Organic Search": 0.136,
    "Paid Search": 0.134,
    "Paid Social": 0.058,
    "Email": 0.172,
    "Referral": 0.140,
    "Direct": 0.128,
}

Q3_CHANNEL_LIFT: dict[str, float] = {
    "Organic Search": 0.009,
    "Paid Search": 0.012,
    "Paid Social": 0.007,
    "Email": 0.006,
    "Referral": 0.012,
    "Direct": 0.012,
}

DEVICES = ("mobile", "desktop", "tablet")
DEVICE_WEIGHTS = np.array([0.52, 0.38, 0.10])

TIERS = ("Standard", "Plus", "VIP")
TIER_WEIGHTS = np.array([0.65, 0.25, 0.10])

CATEGORIES = (
    "Electronics",
    "Home & Kitchen",
    "Apparel",
    "Outdoor & Fitness",
    "Beauty & Care",
    "Office & Desk",
)

# Monthly session totals (59,000 total, within 60,000 +/- 5%).
MONTHLY_SESSIONS: dict[str, int] = {
    "2025-12": 5600,
    "2026-01": 4650,
    "2026-02": 4450,
    "2026-03": 4850,
    "2026-04": 4850,
    "2026-05": 5050,
    "2026-06": 4950,
    "2026-07": 5150,
    "2026-08": 5300,
    "2026-09": 5050,
    "2026-10": 4620,
    "2026-11": 4480,
}

# (campaign_id, name, channel, monthly_spend, start_date, end_date, target_sessions, target_rate)
CAMPAIGN_SPECS: tuple[tuple[int, str, str, float, date, date, int, float], ...] = (
    (
        1,
        "Brand Search Core",
        "Paid Search",
        420.00,
        date(2025, 12, 1),
        date(2026, 11, 30),
        460,
        0.156,
    ),
    (
        2,
        "Non-Brand Generic",
        "Paid Search",
        630.00,
        date(2025, 12, 1),
        date(2026, 11, 30),
        420,
        0.130,
    ),
    (
        3,
        "Competitor Conquest",
        "Paid Search",
        395.00,
        date(2025, 12, 1),
        date(2026, 11, 30),
        290,
        0.118,
    ),
    (4, "Shopping Feed", "Paid Search", 455.00, date(2025, 12, 1), date(2026, 11, 30), 390, 0.162),
    (5, "Holiday Search", "Paid Search", 335.00, date(2025, 12, 1), date(2026, 11, 30), 260, 0.152),
    (
        6,
        "Long-Tail Search",
        "Paid Search",
        165.00,
        date(2025, 12, 1),
        date(2026, 11, 30),
        200,
        0.122,
    ),
    (
        7,
        "Prospecting Video",
        "Paid Social",
        310.00,
        date(2025, 12, 1),
        date(2026, 11, 30),
        135,
        0.105,
    ),
    (
        8,
        "Lookalike Audiences",
        "Paid Social",
        280.00,
        date(2025, 12, 1),
        date(2026, 11, 30),
        125,
        0.102,
    ),
    (
        9,
        "Retargeting Carousel",
        "Paid Social",
        245.00,
        date(2025, 12, 1),
        date(2026, 11, 30),
        120,
        0.112,
    ),
    (
        10,
        "Influencer Collab",
        "Paid Social",
        490.00,
        date(2026, 7, 1),
        date(2026, 11, 30),
        105,
        0.100,
    ),
    (11, "Story Ads Test", "Paid Social", 380.00, date(2026, 7, 1), date(2026, 11, 30), 90, 0.102),
    (12, "Weekly Newsletter", "Email", 145.00, date(2025, 12, 1), date(2026, 11, 30), 330, 0.158),
    (13, "Cart Recovery", "Email", 115.00, date(2025, 12, 1), date(2026, 11, 30), 290, 0.162),
    (14, "Win-Back Series", "Email", 98.00, date(2025, 12, 1), date(2026, 11, 30), 220, 0.150),
    (15, "VIP Early Access", "Email", 122.00, date(2025, 12, 1), date(2026, 11, 30), 205, 0.158),
    (16, "Friend Referral", "Referral", 265.00, date(2025, 12, 1), date(2026, 11, 30), 340, 0.160),
    (
        17,
        "Affiliate Network",
        "Referral",
        345.00,
        date(2025, 12, 1),
        date(2026, 11, 30),
        280,
        0.124,
    ),
    (18, "Alumni Pilot", "Referral", 62.00, date(2026, 8, 1), date(2026, 11, 30), 18, 0.278),
)


# --- Baseline generators --------------------------------------------------------------------


def _generate_customers(rng: np.random.Generator, n_customers: int = 4500) -> pd.DataFrame:
    customer_ids = np.arange(1, n_customers + 1, dtype=np.int32)
    regions = rng.choice(REGIONS, size=n_customers, p=REGION_WEIGHTS)
    tiers = rng.choice(TIERS, size=n_customers, p=TIER_WEIGHTS)

    # Realistic signup dates by tier, with wide within-tier spread to keep VIF low.
    tenure_days = np.empty(n_customers, dtype=np.int32)
    for tier, lo, hi, mean, sd in (
        ("Standard", 30, 520, 210.0, 125.0),
        ("Plus", 90, 760, 380.0, 160.0),
        ("VIP", 210, 1050, 590.0, 190.0),
    ):
        mask = tiers == tier
        draws = rng.normal(loc=mean, scale=sd, size=int(mask.sum()))
        tenure_days[mask] = np.clip(np.rint(draws), lo, hi).astype(np.int32)

    ref_ordinal = pd.Timestamp(TENURE_REF_DATE)
    signup_dates = (ref_ordinal - pd.to_timedelta(tenure_days, unit="D")).date

    return pd.DataFrame(
        {
            "customer_id": customer_ids,
            "signup_date": signup_dates,
            "region": regions,
            "tier": tiers,
            "is_wholesale": np.zeros(n_customers, dtype=bool),
        }
    )


def _generate_campaigns() -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "campaign_id": cid,
                "campaign_name": name,
                "channel": channel,
                "monthly_spend": round(spend, 2),
                "start_date": start,
                "end_date": end,
            }
            for cid, name, channel, spend, start, end, _, _ in CAMPAIGN_SPECS
        ]
    )


def _generate_products(rng: np.random.Generator, n_products: int = 120) -> pd.DataFrame:
    product_ids = np.arange(1, n_products + 1, dtype=np.int32)
    per_cat = n_products // len(CATEGORIES)
    categories = np.repeat(CATEGORIES, per_cat)

    # Smooth log-normal price catalog across $18..$240 (median ~$62).
    raw_prices = np.exp(rng.normal(loc=np.log(62.0), scale=0.48, size=n_products))
    unit_price = np.round(np.clip(raw_prices, 18.0, 240.0), 2)
    # Specialty DTC gross margin ~68%-74% (unit_cost 26%-32% of price).
    cost_ratio = rng.uniform(0.26, 0.32, size=n_products)
    unit_cost = np.round(unit_price * cost_ratio, 2)

    return pd.DataFrame(
        {
            "product_id": product_ids,
            "category": categories,
            "unit_price": unit_price,
            "unit_cost": unit_cost,
        }
    )


def _generate_baseline_sessions(rng: np.random.Generator) -> pd.DataFrame:
    days = pd.date_range(START_DATE, END_DATE, freq="D")
    dow_traffic = np.array([1.02, 1.06, 1.05, 1.03, 0.99, 0.92, 0.93])

    day_counts: list[int] = []
    for month_label, target_n in MONTHLY_SESSIONS.items():
        month_days = days[days.strftime("%Y-%m") == month_label]
        weights = dow_traffic[month_days.day_of_week.to_numpy()]
        weights = weights / weights.sum()
        floor = 30
        remainder = target_n - floor * len(month_days)
        counts = floor + rng.multinomial(remainder, weights)
        day_counts.extend(counts.tolist())

    day_counts_arr = np.asarray(day_counts, dtype=np.int64)
    total_sessions = int(day_counts_arr.sum())
    day_idx = np.repeat(np.arange(len(days), dtype=np.int64), day_counts_arr)
    session_dates = days.to_numpy()[day_idx]

    # Session timestamps within 00:00:00..23:39:59 so order_ts stays on the same day.
    seconds_in_day = rng.integers(0, 23 * 3600 + 40 * 60, size=total_sessions)
    session_ts = session_dates.astype("datetime64[s]") + seconds_in_day.astype("timedelta64[s]")

    channels = rng.choice(CHANNELS, size=total_sessions, p=BASE_CHANNEL_WEIGHTS)
    regions = rng.choice(REGIONS, size=total_sessions, p=REGION_WEIGHTS)
    devices = rng.choice(DEVICES, size=total_sessions, p=DEVICE_WEIGHTS)

    # Guarantee at least one session per device on every day.
    for d_i in range(len(days)):
        start_i = int(day_counts_arr[:d_i].sum())
        for offset, dev in enumerate(DEVICES):
            if not np.any(devices[start_i : start_i + day_counts_arr[d_i]] == dev):
                devices[start_i + offset] = dev

    # Baseline checkout latency with weekly seasonality and ~2% daily mean noise.
    dow_per_day = days.day_of_week.to_numpy()
    mobile_dow = np.array([-18.0, -22.0, -14.0, 0.0, 14.0, 34.0, 6.0])
    desktop_dow = np.array([-8.0, -10.0, -6.0, 0.0, 6.0, 14.0, 4.0])
    tablet_dow = np.array([-12.0, -14.0, -8.0, 0.0, 10.0, 22.0, 4.0])

    daily_mobile_noise = rng.normal(0.0, 14.0, size=len(days))
    daily_desktop_noise = rng.normal(0.0, 8.0, size=len(days))
    daily_tablet_noise = rng.normal(0.0, 10.0, size=len(days))

    latency = np.empty(total_sessions, dtype=np.float64)
    is_mobile = devices == "mobile"
    is_desktop = devices == "desktop"
    is_tablet = devices == "tablet"

    latency[is_mobile] = (
        820.0
        + mobile_dow[dow_per_day[day_idx[is_mobile]]]
        + daily_mobile_noise[day_idx[is_mobile]]
        + rng.normal(0.0, 55.0, size=int(is_mobile.sum()))
    )
    latency[is_desktop] = (
        480.0
        + desktop_dow[dow_per_day[day_idx[is_desktop]]]
        + daily_desktop_noise[day_idx[is_desktop]]
        + rng.normal(0.0, 38.0, size=int(is_desktop.sum()))
    )
    latency[is_tablet] = (
        650.0
        + tablet_dow[dow_per_day[day_idx[is_tablet]]]
        + daily_tablet_noise[day_idx[is_tablet]]
        + rng.normal(0.0, 45.0, size=int(is_tablet.sum()))
    )
    checkout_latency_ms = np.clip(np.rint(latency), 120, 3000).astype(np.int32)

    # Baseline conversion probabilities by channel + gentle seasonal rhythm.
    p_conv = np.array([BASE_CHANNEL_RATES[ch] for ch in channels], dtype=np.float64)
    month_str = pd.DatetimeIndex(session_dates).strftime("%Y-%m").to_numpy()
    p_conv[month_str == "2025-12"] *= 1.03
    p_conv[month_str == "2026-01"] *= 0.96
    p_conv[month_str == "2026-02"] *= 0.97

    converted = rng.random(total_sessions) < p_conv

    return pd.DataFrame(
        {
            "session_id": np.arange(1, total_sessions + 1, dtype=np.int64),
            "session_ts": session_ts,
            "customer_id": pd.Series(pd.NA, index=range(total_sessions), dtype="Int64"),
            "campaign_id": pd.Series(pd.NA, index=range(total_sessions), dtype="Int64"),
            "channel": channels,
            "device": devices,
            "region": regions,
            "checkout_latency_ms": checkout_latency_ms,
            "converted": converted,
            "_p_conv": p_conv,
            "_month": month_str,
        }
    )


# --- Planted traps (tuned in order T2 -> T1 -> T3 -> T4 -> T5 -> T6) ------------------------


def plant_simpsons_paradox(sessions: pd.DataFrame, rng: np.random.Generator) -> None:
    """Trap 2: Q3 Paid Social surge lowers overall conversion while every channel improves."""
    q3_mask = sessions["_month"].isin(("2026-07", "2026-08", "2026-09")).to_numpy()
    n_q3 = int(q3_mask.sum())

    # Shift Q3 traffic mix heavily toward lower-converting Paid Social (+14.5 pp).
    q3_channels = rng.choice(CHANNELS, size=n_q3, p=Q3_CHANNEL_WEIGHTS)
    sessions.loc[q3_mask, "channel"] = q3_channels

    # Lift conversion probability in ALL 6 channels in Q3.
    q3_rates = np.array(
        [BASE_CHANNEL_RATES[ch] + Q3_CHANNEL_LIFT[ch] for ch in q3_channels],
        dtype=np.float64,
    )
    sessions.loc[q3_mask, "_p_conv"] = q3_rates
    sessions.loc[q3_mask, "converted"] = rng.random(n_q3) < q3_rates


def plant_phantom_crisis(sessions: pd.DataFrame, rng: np.random.Generator) -> None:
    """Trap 1: Oct->Nov conversion drops ~5.5% relative, purely within noise (p > 0.25)."""
    oct_mask = (sessions["_month"] == "2026-10").to_numpy()
    nov_mask = (sessions["_month"] == "2026-11").to_numpy()

    oct_p = sessions.loc[oct_mask, "_p_conv"].to_numpy() * 0.915
    nov_p = sessions.loc[nov_mask, "_p_conv"].to_numpy() * 0.910

    sessions.loc[oct_mask, "_p_conv"] = oct_p
    sessions.loc[nov_mask, "_p_conv"] = nov_p
    sessions.loc[oct_mask, "converted"] = rng.random(int(oct_mask.sum())) < oct_p
    sessions.loc[nov_mask, "converted"] = rng.random(int(nov_mask.sum())) < nov_p


def plant_small_sample_mirage(sessions: pd.DataFrame, rng: np.random.Generator) -> None:
    """Trap 3: Partial campaign attribution with one tiny pilot (n=18) topping raw conversion.

    Attribution is drawn from existing sessions within each campaign's channel and flight dates
    without altering overall channel/month conversion totals.
    """
    session_dates = pd.to_datetime(sessions["session_ts"]).dt.date.to_numpy()
    channels = sessions["channel"].to_numpy()
    converted = sessions["converted"].to_numpy()
    assigned = np.zeros(len(sessions), dtype=bool)
    campaign_ids = np.full(len(sessions), -1, dtype=np.int64)

    for cid, _, channel, _, start, end, target_n, target_rate in CAMPAIGN_SPECS:
        eligible = (
            (~assigned) & (channels == channel) & (session_dates >= start) & (session_dates <= end)
        )
        conv_idx = np.flatnonzero(eligible & converted)
        nonconv_idx = np.flatnonzero(eligible & (~converted))

        if cid == 18:
            # Small-sample pilot: n = 18 sessions, k = 5 conversions (27.8% raw).
            n_pick = target_n
            k_pick = 5
        else:
            n_pick = min(target_n, len(conv_idx) + len(nonconv_idx))
            k_pick = int(rng.binomial(n_pick, target_rate))
            k_pick = min(k_pick, len(conv_idx))
            if n_pick - k_pick > len(nonconv_idx):
                k_pick = n_pick - len(nonconv_idx)

        picked_conv = (
            rng.choice(conv_idx, size=k_pick, replace=False)
            if k_pick > 0
            else np.array([], dtype=np.int64)
        )
        n_non = n_pick - k_pick
        picked_non = (
            rng.choice(nonconv_idx, size=n_non, replace=False)
            if n_non > 0
            else np.array([], dtype=np.int64)
        )
        picked = np.concatenate([picked_conv, picked_non])

        assigned[picked] = True
        campaign_ids[picked] = cid

    sessions["campaign_id"] = pd.Series(
        np.where(campaign_ids > 0, campaign_ids, pd.NA), dtype="Int64"
    )


def _generate_baseline_orders(
    customers: pd.DataFrame,
    products: pd.DataFrame,
    sessions: pd.DataFrame,
    rng: np.random.Generator,
) -> pd.DataFrame:
    """Build 1:1 fact_orders for converted sessions and assign customers to sessions."""
    # Reserve last 6 customers as wholesale accounts for Trap 4 (no retail orders).
    retail_customers = customers.iloc[:-6].copy()
    retail_ids = retail_customers["customer_id"].to_numpy(dtype=np.int32)
    retail_tiers = retail_customers["tier"].to_numpy()
    retail_signups = pd.to_datetime(retail_customers["signup_date"]).to_numpy()

    # Higher-tier customers order much more frequently (realistic loyalty / LTV gradient).
    tier_freq = np.where(retail_tiers == "VIP", 5.2, np.where(retail_tiers == "Plus", 2.0, 1.0))
    tier_freq = tier_freq / tier_freq.sum()

    # Assign anonymous vs identified customers for unconverted sessions (~55% identified).
    n_sessions = len(sessions)
    sess_cust = np.full(n_sessions, -1, dtype=np.int64)
    unconv_idx = np.flatnonzero(~sessions["converted"].to_numpy())
    id_mask = rng.random(len(unconv_idx)) < 0.55
    sess_cust[unconv_idx[id_mask]] = rng.choice(retail_ids, size=int(id_mask.sum()), p=tier_freq)

    # Converted sessions -> orders.
    conv_idx = np.flatnonzero(sessions["converted"].to_numpy())
    n_orders = len(conv_idx)
    conv_sessions = sessions.iloc[conv_idx]
    order_session_ts = conv_sessions["session_ts"].to_numpy()
    order_lag = rng.integers(120, 900, size=n_orders).astype("timedelta64[s]")
    order_ts = order_session_ts + order_lag

    # Draw retail customers; ensure signup_date <= order_ts.
    chosen_pos = rng.choice(len(retail_ids), size=n_orders, p=tier_freq)
    order_dates_ns = order_ts.astype("datetime64[ns]")
    invalid = retail_signups[chosen_pos] > order_dates_ns
    early_mask = retail_signups <= np.datetime64(START_DATE)
    early_pos = np.flatnonzero(early_mask)
    early_weights = tier_freq[early_pos]
    early_weights = early_weights / early_weights.sum()
    if np.any(invalid):
        chosen_pos[invalid] = rng.choice(early_pos, size=int(invalid.sum()), p=early_weights)

    order_customer_ids = retail_ids[chosen_pos]
    order_tiers = retail_tiers[chosen_pos]
    sess_cust[conv_idx] = order_customer_ids

    sessions["customer_id"] = pd.Series(np.where(sess_cust > 0, sess_cust, pd.NA), dtype="Int64")

    # Smooth tier-stratified product & quantity selection (VIP > Plus > Standard).
    prod_prices = products["unit_price"].to_numpy(dtype=np.float64)
    prod_costs = products["unit_cost"].to_numpy(dtype=np.float64)
    prod_ids = products["product_id"].to_numpy(dtype=np.int32)

    tier_prod_weights: dict[str, np.ndarray] = {}
    for tier, exp in (("Standard", -0.35), ("Plus", 0.25), ("VIP", 1.10)):
        w = np.power(prod_prices, exp)
        tier_prod_weights[tier] = w / w.sum()

    prod_idx = np.empty(n_orders, dtype=np.int64)
    quantity = np.empty(n_orders, dtype=np.int32)
    for tier, qty_probs in (
        ("Standard", np.array([0.82, 0.14, 0.03, 0.01])),
        ("Plus", np.array([0.64, 0.25, 0.08, 0.03])),
        ("VIP", np.array([0.26, 0.34, 0.26, 0.14])),
    ):
        mask = order_tiers == tier
        cnt = int(mask.sum())
        prod_idx[mask] = rng.choice(len(prod_ids), size=cnt, p=tier_prod_weights[tier])
        quantity[mask] = rng.choice(np.array([1, 2, 3, 4], dtype=np.int32), size=cnt, p=qty_probs)

    gross_revenue = np.round(quantity * prod_prices[prod_idx], 2)
    cogs = np.round(quantity * prod_costs[prod_idx], 2)
    discount_amount = np.zeros(n_orders, dtype=np.float64)
    net_margin = np.round(gross_revenue - discount_amount - cogs, 2)

    return pd.DataFrame(
        {
            "order_id": np.arange(1, n_orders + 1, dtype=np.int64),
            "session_id": conv_sessions["session_id"].to_numpy(dtype=np.int64),
            "customer_id": order_customer_ids,
            "campaign_id": conv_sessions["campaign_id"].reset_index(drop=True),
            "product_id": prod_ids[prod_idx],
            "order_ts": order_ts,
            "quantity": quantity,
            "gross_revenue": gross_revenue,
            "discount_amount": discount_amount,
            "promo_code": pd.Series(pd.NA, index=range(n_orders), dtype="string"),
            "cogs": cogs,
            "net_margin": net_margin,
        }
    )


def plant_whale_skew(
    customers: pd.DataFrame,
    products: pd.DataFrame,
    sessions: pd.DataFrame,
    orders: pd.DataFrame,
    rng: np.random.Generator,
) -> None:
    """Trap 4: Q3 mean AOV surges +18% from 6 wholesale orders while median AOV dips ~4%."""
    whale_customer_ids = customers["customer_id"].iloc[-6:].to_numpy(dtype=np.int32)
    whale_mask = customers["customer_id"].isin(whale_customer_ids)
    customers.loc[whale_mask, "is_wholesale"] = True
    customers.loc[whale_mask, "tier"] = "VIP"
    # Ensure wholesale accounts signed up before the observation window (before Q3 orders).
    customers.loc[whale_mask, "signup_date"] = customers.loc[whale_mask, "signup_date"].apply(
        lambda d: min(d, date(2025, 11, 30))
    )

    order_months = pd.to_datetime(orders["order_ts"]).dt.strftime("%Y-%m").to_numpy()
    q3_mask = np.isin(order_months, ("2026-07", "2026-08", "2026-09"))
    q3_indices = np.flatnonzero(q3_mask)

    # Mild Q3 retail basket shift (~4% lower median as Paid Social brings smaller baskets).
    prod_order = np.argsort(products["unit_price"].to_numpy())
    prod_prices = products["unit_price"].to_numpy(dtype=np.float64)
    prod_costs = products["unit_cost"].to_numpy(dtype=np.float64)
    prod_ids = products["product_id"].to_numpy(dtype=np.int32)
    id_to_rank = {int(prod_ids[idx]): rank for rank, idx in enumerate(prod_order)}

    shift_mask = rng.random(len(q3_indices)) < 0.09
    shifted_orders = q3_indices[shift_mask]
    for oi in shifted_orders:
        cur_rank = id_to_rank[int(orders.at[oi, "product_id"])]
        new_rank = max(0, cur_rank - int(rng.integers(3, 10)))
        new_prod_pos = prod_order[new_rank]
        qty = int(orders.at[oi, "quantity"])
        rev = round(qty * float(prod_prices[new_prod_pos]), 2)
        cost = round(qty * float(prod_costs[new_prod_pos]), 2)
        orders.at[oi, "product_id"] = int(prod_ids[new_prod_pos])
        orders.at[oi, "gross_revenue"] = rev
        orders.at[oi, "cogs"] = cost
        orders.at[oi, "net_margin"] = round(rev - cost, 2)

    # Convert 6 unattributed Q3 orders to wholesale bulk orders (no effect on T1-T3).
    unattributed_q3 = q3_indices[orders.loc[q3_indices, "campaign_id"].isna().to_numpy()]
    whale_order_pos = rng.choice(unattributed_q3, size=6, replace=False)
    whale_order_pos.sort()

    # 6 bulk wholesale orders totaling ~$58k-$64k lift Q3 mean AOV ~+18% over Q2.
    high_prod_candidates = prod_order[-20:]
    whale_quantities = np.array([62, 72, 82, 92, 104, 116], dtype=np.int32)
    sess_id_to_idx = pd.Series(sessions.index.to_numpy(), index=sessions["session_id"].to_numpy())

    for k, oi in enumerate(whale_order_pos):
        p_pos = int(rng.choice(high_prod_candidates))
        qty = int(whale_quantities[k])
        unit_p = float(prod_prices[p_pos])
        rev = round(qty * unit_p, 2)
        # B2B bulk wholesale carries thinner fulfillment/wholesale margin (~25% vs ~65% DTC).
        cost = round(0.75 * rev, 2)
        cid = int(whale_customer_ids[k])

        orders.at[oi, "customer_id"] = cid
        orders.at[oi, "product_id"] = int(prod_ids[p_pos])
        orders.at[oi, "quantity"] = qty
        orders.at[oi, "gross_revenue"] = rev
        orders.at[oi, "discount_amount"] = 0.0
        orders.at[oi, "promo_code"] = pd.NA
        orders.at[oi, "cogs"] = cost
        orders.at[oi, "net_margin"] = round(rev - cost, 2)

        sid = int(orders.at[oi, "session_id"])
        sessions.at[int(sess_id_to_idx[sid]), "customer_id"] = cid


def plant_confounded_promo(
    customers: pd.DataFrame,
    orders: pd.DataFrame,
    rng: np.random.Generator,
) -> None:
    """Trap 5: SAVE20 goes disproportionately to VIPs (naive LTV higher, adjusted margin lower)."""
    cust_lookup = customers.set_index("customer_id")
    order_tiers = cust_lookup.loc[orders["customer_id"], "tier"].to_numpy()
    order_wholesale = cust_lookup.loc[orders["customer_id"], "is_wholesale"].to_numpy()

    promo_prob = np.where(
        order_wholesale,
        0.0,
        np.where(order_tiers == "VIP", 0.65, np.where(order_tiers == "Plus", 0.15, 0.06)),
    )
    used_promo = rng.random(len(orders)) < promo_prob

    gross = orders["gross_revenue"].to_numpy(dtype=np.float64)
    cogs = orders["cogs"].to_numpy(dtype=np.float64)
    discount = np.where(used_promo, np.round(0.20 * gross, 2), 0.0)
    margin = np.round(gross - discount - cogs, 2)

    orders["promo_code"] = pd.Series(np.where(used_promo, "SAVE20", pd.NA), dtype="string")
    orders["discount_amount"] = discount
    orders["net_margin"] = margin


def plant_mobile_latency_changepoint(sessions: pd.DataFrame) -> None:
    """Trap 6: Permanent +172 ms (+21%) mobile checkout latency regression on 2026-08-12."""
    mobile_post = (sessions["device"] == "mobile") & (
        pd.to_datetime(sessions["session_ts"]) >= CHANGEPOINT_DATE
    )
    sessions.loc[mobile_post, "checkout_latency_ms"] = (
        sessions.loc[mobile_post, "checkout_latency_ms"] + 172
    )


# --- Measurement helpers (computed from the built views) ------------------------------------


def _fit_beta_binomial(successes: np.ndarray, trials: np.ndarray) -> tuple[float, float]:
    i = np.arange(trials.max())
    hits = (successes[:, None] > i).sum(axis=0)
    misses = ((trials - successes)[:, None] > i).sum(axis=0)
    all_trials = (trials[:, None] > i).sum(axis=0)

    def nll(theta: np.ndarray) -> float:
        mean, rest = special.expit(theta[0]), special.expit(-theta[0])
        step = i * np.exp(-theta[1])
        return -float(
            hits @ np.log(mean + step) + misses @ np.log(rest + step) - all_trials @ np.log1p(step)
        )

    pooled = successes.sum() / trials.sum()
    fits = [
        optimize.minimize(
            nll,
            x0=[special.logit(pooled), np.log(start)],
            method="Nelder-Mead",
            bounds=[(-10, 10), (np.log(1e-2), np.log(1e6))],
            options={"xatol": 1e-8, "fatol": 1e-9, "maxiter": 5_000},
        )
        for start in (10, 100, 1_000)
    ]
    best = min((f for f in fits if f.success), key=lambda f: f.fun)
    mean, kappa = float(special.expit(best.x[0])), float(np.exp(best.x[1]))
    return mean * kappa, (1.0 - mean) * kappa


def _best_level_shift(series: pd.Series, known: tuple[int, ...] = ()) -> tuple[int, float]:
    t = np.arange(len(series))
    values = series.to_numpy(dtype=float)
    weekday = pd.get_dummies(series.index.day_of_week).to_numpy(dtype=float)
    base = np.column_stack([weekday, t / len(t)] + [(t >= s).astype(float) for s in known])
    best: tuple[float, int, float] | None = None
    for split in range(21, len(series) - 21 + 1):
        if any(abs(split - other) < 7 for other in known):
            continue
        design = np.column_stack([base, (t >= split).astype(float)])
        coef = np.linalg.lstsq(design, values, rcond=None)[0]
        sse = float(((values - design @ coef) ** 2).sum())
        if best is None or sse < best[0]:
            best = (sse, split, float(coef[-1]))
    assert best is not None
    return best[1], best[2]


def measure_traps(conn: duckdb.DuckDBPyConnection) -> dict[str, float]:
    """Measure all 6 planted traps directly from the semantic views."""
    measured: dict[str, float] = {}

    # T1: Phantom Crisis
    kpis = conn.execute("SELECT month, sessions, orders FROM vw_monthly_kpis ORDER BY month").df()
    kpis["m"] = pd.to_datetime(kpis["month"]).dt.strftime("%Y-%m")
    kpis = kpis.set_index("m")
    pair = kpis.loc[["2026-10", "2026-11"]]
    s_pair = pair["sessions"].to_numpy(dtype=float)
    o_pair = pair["orders"].to_numpy(dtype=float)
    r_oct, r_nov = o_pair / s_pair
    t1_drop = float(1.0 - r_nov / r_oct)
    _, t1_p = proportions_ztest(o_pair[::-1], s_pair[::-1])
    measured["t1_relative_drop"] = t1_drop
    measured["t1_p_value"] = float(t1_p)

    # T2: Simpson's Paradox
    funnel = conn.execute(
        "SELECT channel, month, sessions, orders, spend FROM vw_channel_funnel"
    ).df()
    funnel["m"] = pd.to_datetime(funnel["month"]).dt.strftime("%Y-%m")
    q2 = (
        funnel[funnel["m"].isin(("2026-04", "2026-05", "2026-06"))]
        .groupby("channel")[["sessions", "orders", "spend"]]
        .sum()
    )
    q3 = (
        funnel[funnel["m"].isin(("2026-07", "2026-08", "2026-09"))]
        .groupby("channel")[["sessions", "orders", "spend"]]
        .sum()
    )
    r2, r3 = q2["orders"] / q2["sessions"], q3["orders"] / q3["sessions"]
    s2, s3 = q2["sessions"] / q2["sessions"].sum(), q3["sessions"] / q3["sessions"].sum()
    measured["t2_overall_q2"] = float(q2["orders"].sum() / q2["sessions"].sum())
    measured["t2_overall_q3"] = float(q3["orders"].sum() / q3["sessions"].sum())
    measured["t2_rate_effect_pp"] = float(((r3 - r2) * (s2 + s3) / 2).sum() * 100.0)
    measured["t2_mix_effect_pp"] = float(((s3 - s2) * (r2 + r3) / 2).sum() * 100.0)
    measured["t2_paid_social_share_rise_pp"] = float(
        (s3["Paid Social"] - s2["Paid Social"]) * 100.0
    )
    measured["t2_spend_q2"] = float(q2["spend"].sum())
    measured["t2_spend_q3"] = float(q3["spend"].sum())

    # T3: Small-Sample Mirage
    camps = conn.execute(
        "SELECT campaign_id, sessions, orders FROM vw_campaign_performance ORDER BY campaign_id"
    ).df()
    n_c = camps["sessions"].to_numpy(dtype=int)
    k_c = camps["orders"].to_numpy(dtype=int)
    raw = k_c / n_c
    top = int(np.argmax(raw))
    alpha, beta = _fit_beta_binomial(k_c, n_c)
    shrunk = (alpha + k_c) / (alpha + beta + n_c)
    shrunk_rank = int((shrunk > shrunk[top]).sum()) + 1
    pooled = float(k_c.sum() / n_c.sum())
    pvals = [
        stats.binomtest(int(a), int(b), pooled, alternative="two-sided").pvalue
        for a, b in zip(k_c, n_c, strict=True)
    ]
    sig, qvals, _, _ = multipletests(pvals, alpha=0.05, method="fdr_bh")
    measured["t3_top_n"] = float(n_c[top])
    measured["t3_top_raw_rate"] = float(raw[top])
    measured["t3_top_shrunk_rate"] = float(shrunk[top])
    measured["t3_top_shrunk_rank"] = float(shrunk_rank)
    measured["t3_prior_kappa"] = float(alpha + beta)
    measured["t3_n_significant"] = float(sig.sum())
    measured["t3_min_q"] = float(qvals.min())

    # T4: Whale Skew
    orders_df = conn.execute(
        "SELECT order_id, customer_id, order_ts, gross_revenue, net_margin, promo_code,"
        " is_wholesale FROM vw_order_values ORDER BY order_id"
    ).df()
    orders_df["gross_revenue"] = orders_df["gross_revenue"].astype(float)
    orders_df["net_margin"] = orders_df["net_margin"].astype(float)
    o_m = pd.to_datetime(orders_df["order_ts"]).dt.strftime("%Y-%m")
    v2 = orders_df.loc[o_m.isin(("2026-04", "2026-05", "2026-06")), "gross_revenue"].to_numpy()
    q3_o = orders_df[o_m.isin(("2026-07", "2026-08", "2026-09"))]
    v3 = q3_o["gross_revenue"].to_numpy()
    measured["t4_mean_aov_change"] = float(v3.mean() / v2.mean() - 1.0)
    measured["t4_median_aov_change"] = float(np.median(v3) / np.median(v2) - 1.0)
    measured["t4_q3_wholesale_orders"] = float(q3_o["is_wholesale"].sum())
    measured["t4_q3_skew"] = float(stats.skew(v3))

    # T5: Confounded Promo
    cust_df = conn.execute(
        "SELECT customer_id, tier, tenure_days, lifetime_revenue FROM vw_customer_ltv"
    ).df()
    orders_df["promo"] = orders_df["promo_code"].eq("SAVE20").fillna(False).astype(int)
    frame = orders_df.merge(cust_df, on="customer_id", how="left")
    frame["tenure_days"] = frame["tenure_days"].astype(float)
    frame["lifetime_revenue"] = frame["lifetime_revenue"].astype(float)
    buyers = frame.groupby("customer_id").agg(
        used_promo=("promo", "max"), ltv=("lifetime_revenue", "first")
    )
    naive = ols("net_margin ~ promo", data=frame).fit()
    model = ols("net_margin ~ promo + tenure_days + C(tier)", data=frame).fit()
    vifs = [
        variance_inflation_factor(model.model.exog, i)
        for i, term in enumerate(model.model.exog_names)
        if term != "Intercept"
    ]
    share = frame.groupby("tier")["promo"].mean()
    measured["t5_ltv_promo"] = float(buyers.loc[buyers["used_promo"] == 1, "ltv"].mean())
    measured["t5_ltv_other"] = float(buyers.loc[buyers["used_promo"] == 0, "ltv"].mean())
    measured["t5_naive_promo_coef"] = float(naive.params["promo"])
    measured["t5_adjusted_promo_coef"] = float(model.params["promo"])
    measured["t5_adjusted_promo_p"] = float(model.pvalues["promo"])
    measured["t5_vip_promo_share"] = float(share["VIP"])
    measured["t5_standard_promo_share"] = float(share["Standard"])
    measured["t5_max_vif"] = float(max(vifs))

    # T6: Mobile latency changepoint
    lat = conn.execute(
        "SELECT date, device, avg_checkout_latency_ms FROM vw_mobile_latency_daily ORDER BY date"
    ).df()
    mob_df = lat[lat["device"] == "mobile"]
    desk_df = lat[lat["device"] == "desktop"]
    mobile = pd.Series(
        mob_df["avg_checkout_latency_ms"].to_numpy(dtype=float),
        index=pd.DatetimeIndex(pd.to_datetime(mob_df["date"])),
    )
    desktop = pd.Series(
        desk_df["avg_checkout_latency_ms"].to_numpy(dtype=float),
        index=pd.DatetimeIndex(pd.to_datetime(desk_df["date"])),
    )
    split, step = _best_level_shift(mobile)
    rel = float(step / mobile.iloc[:split].mean())
    _, step2 = _best_level_shift(mobile, known=(split,))
    rel2 = float(step2 / mobile.iloc[:split].mean())
    d_split, d_step = _best_level_shift(desktop)
    d_rel = float(d_step / desktop.iloc[:d_split].mean())
    resid = STL(mobile, period=7, robust=False).fit().resid.to_numpy()
    cusum = np.cumsum(resid - resid.mean())
    detected = int(np.argmax(np.abs(cusum))) + 1
    measured["t6_step_ms"] = float(step)
    measured["t6_step_relative"] = rel
    measured["t6_second_relative"] = rel2
    measured["t6_desktop_relative"] = d_rel
    measured["t6_cusum_error_days"] = float(detected - split)

    return measured


# --- Public entrypoint ----------------------------------------------------------------------


def build(path: Path) -> dict[str, float]:
    """Generate the deterministic NovaCart DuckDB at `path` and return measured trap stats."""
    db_path = Path(path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    for target in (db_path, db_path.with_name(db_path.name + ".wal")):
        if target.exists():
            target.unlink()

    # Independent deterministic child generators spawned from SEED so each stage is modular.
    ss = np.random.SeedSequence(SEED)
    (
        rng_cust,
        rng_prod,
        rng_sess,
        rng_t2,
        rng_t1,
        rng_t3,
        rng_orders,
        rng_t4,
        rng_t5,
    ) = [np.random.default_rng(child) for child in ss.spawn(9)]

    # 1. Clean baseline dimensions & sessions
    customers = _generate_customers(rng_cust)
    campaigns = _generate_campaigns()
    products = _generate_products(rng_prod)
    sessions = _generate_baseline_sessions(rng_sess)

    # 2. Conversion-interacting traps: T2 -> T1 -> T3
    plant_simpsons_paradox(sessions, rng_t2)
    plant_phantom_crisis(sessions, rng_t1)
    plant_small_sample_mirage(sessions, rng_t3)

    # 3. Orders baseline + value/margin/latency traps: T4 -> T5 -> T6
    orders = _generate_baseline_orders(customers, products, sessions, rng_orders)
    plant_whale_skew(customers, products, sessions, orders, rng_t4)
    plant_confounded_promo(customers, orders, rng_t5)
    plant_mobile_latency_changepoint(sessions)

    # Drop generator-only scratch columns and enforce deterministic primary-key order.
    sessions_out = sessions.drop(columns=["_p_conv", "_month"]).sort_values("session_id")
    customers_out = customers.sort_values("customer_id")
    campaigns_out = campaigns.sort_values("campaign_id")
    products_out = products.sort_values("product_id")
    orders_out = orders.sort_values("order_id")

    schema_sql = (SQL_DIR / "01_schema.sql").read_text(encoding="utf-8")
    views_sql = (SQL_DIR / "02_semantic_views.sql").read_text(encoding="utf-8")

    conn = duckdb.connect(str(db_path))
    try:
        conn.execute(schema_sql)
        conn.register("_customers", customers_out)
        conn.execute("INSERT INTO dim_customers SELECT * FROM _customers")
        conn.register("_campaigns", campaigns_out)
        conn.execute("INSERT INTO dim_campaigns SELECT * FROM _campaigns")
        conn.register("_products", products_out)
        conn.execute("INSERT INTO dim_products SELECT * FROM _products")
        conn.register("_sessions", sessions_out)
        conn.execute("INSERT INTO fact_sessions SELECT * FROM _sessions")
        conn.register("_orders", orders_out)
        conn.execute("INSERT INTO fact_orders SELECT * FROM _orders")
        for view_name in ("_customers", "_campaigns", "_products", "_sessions", "_orders"):
            conn.unregister(view_name)

        conn.execute(views_sql)
        measured = measure_traps(conn)
    finally:
        conn.close()

    return measured


def main() -> None:
    target = dataset_path(NOVACART_DATASET)
    t0 = time.perf_counter()
    measured = build(target)
    elapsed = time.perf_counter() - t0
    print(f"Built {target} in {elapsed:.2f}s")
    for key, value in measured.items():
        print(f"  {key}: {value:.6g}")


if __name__ == "__main__":
    main()
