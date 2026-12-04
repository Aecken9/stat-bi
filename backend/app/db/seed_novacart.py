"""Deterministic NovaCart synthetic dataset generator with 6 planted statistical traps.

Spec: docs/contracts/DATA_SPEC.md
Acceptance tests: backend/tests/test_traps.py

Run directly via:
    cd backend && uv run python -m app.db.seed_novacart
"""

from __future__ import annotations

import os
import time
import uuid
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
    "Organic Search": 0.131,
    "Paid Search": 0.130,
    "Paid Social": 0.070,
    "Email": 0.162,
    "Referral": 0.135,
    "Direct": 0.124,
}

Q3_CHANNEL_LIFT: dict[str, float] = {
    "Organic Search": 0.007,
    "Paid Search": 0.008,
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

# (campaign_id, name, channel, monthly_spend, start_date, end_date, target_sessions)
# Campaigns 1-17 are attributed purely independently of conversion outcome; campaign 18 is the
# small-sample pilot (n=18) for T3. Bounded Paid Social/Email sizes keep all 18 campaigns
# non-significant after BH-FDR against both the pooled rate and each campaign's own channel rate.
CAMPAIGN_SPECS: tuple[tuple[int, str, str, float, date, date, int], ...] = (
    (1, "Brand Search Core", "Paid Search", 420.00, date(2025, 12, 1), date(2026, 11, 30), 310),
    (2, "Non-Brand Generic", "Paid Search", 630.00, date(2025, 12, 1), date(2026, 11, 30), 285),
    (3, "Competitor Conquest", "Paid Search", 395.00, date(2025, 12, 1), date(2026, 11, 30), 240),
    (4, "Shopping Feed", "Paid Search", 455.00, date(2025, 12, 1), date(2026, 11, 30), 295),
    (5, "Holiday Search", "Paid Search", 335.00, date(2025, 12, 1), date(2026, 11, 30), 225),
    (6, "Long-Tail Search", "Paid Search", 165.00, date(2025, 12, 1), date(2026, 11, 30), 195),
    (7, "Prospecting Video", "Paid Social", 310.00, date(2025, 12, 1), date(2026, 11, 30), 76),
    (8, "Lookalike Audiences", "Paid Social", 280.00, date(2025, 12, 1), date(2026, 11, 30), 72),
    (9, "Retargeting Carousel", "Paid Social", 245.00, date(2025, 12, 1), date(2026, 11, 30), 68),
    (10, "Influencer Collab", "Paid Social", 490.00, date(2026, 7, 1), date(2026, 11, 30), 66),
    (11, "Story Ads Test", "Paid Social", 380.00, date(2026, 7, 1), date(2026, 11, 30), 62),
    (12, "Weekly Newsletter", "Email", 145.00, date(2025, 12, 1), date(2026, 11, 30), 235),
    (13, "Cart Recovery", "Email", 115.00, date(2025, 12, 1), date(2026, 11, 30), 220),
    (14, "Win-Back Series", "Email", 98.00, date(2025, 12, 1), date(2026, 11, 30), 205),
    (15, "VIP Early Access", "Email", 122.00, date(2025, 12, 1), date(2026, 11, 30), 190),
    (16, "Friend Referral", "Referral", 265.00, date(2025, 12, 1), date(2026, 11, 30), 260),
    (17, "Affiliate Network", "Referral", 345.00, date(2025, 12, 1), date(2026, 11, 30), 220),
    (18, "Alumni Pilot", "Referral", 62.00, date(2026, 8, 1), date(2026, 11, 30), 18),
)


# --- Baseline generators --------------------------------------------------------------------


def _generate_customers(rng: np.random.Generator, n_customers: int = 4500) -> pd.DataFrame:
    customer_ids = np.arange(1, n_customers + 1, dtype=np.int32)
    regions = rng.choice(REGIONS, size=n_customers, p=REGION_WEIGHTS)
    tiers = rng.choice(TIERS, size=n_customers, p=TIER_WEIGHTS)

    # All customers signed up strictly before START_DATE (2025-12-01), so tenure_days >= 366
    # when measured to TENURE_REF_DATE (2026-11-30). This guarantees zero sessions/orders predate
    # signup and keeps the monthly tier mix stationary across the entire observation window.
    tenure_days = np.empty(n_customers, dtype=np.int32)
    for tier, lo, hi, mean, sd in (
        ("Standard", 366, 880, 540.0, 125.0),
        ("Plus", 420, 1120, 730.0, 160.0),
        ("VIP", 550, 1450, 960.0, 195.0),
    ):
        mask = tiers == tier
        draws = rng.normal(loc=mean, scale=sd, size=int(mask.sum()))
        tenure_days[mask] = np.clip(np.rint(draws), lo, hi).astype(np.int32)

    ref_ts = pd.Timestamp(TENURE_REF_DATE)
    signup_dates = (ref_ts - pd.to_timedelta(tenure_days, unit="D")).date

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
            for cid, name, channel, spend, start, end, _ in CAMPAIGN_SPECS
        ]
    )


def _generate_products(rng: np.random.Generator, n_products: int = 120) -> pd.DataFrame:
    product_ids = np.arange(1, n_products + 1, dtype=np.int32)
    per_cat = n_products // len(CATEGORIES)
    categories = np.repeat(CATEGORIES, per_cat)

    # Smooth log-normal price catalog across $18..$240 (median ~$62).
    raw_prices = np.exp(rng.normal(loc=np.log(62.0), scale=0.48, size=n_products))
    unit_price = np.round(np.clip(raw_prices, 18.0, 240.0), 2)
    # Specialty DTC gross margin ~62%-68% (unit_cost 32%-38% of price).
    cost_ratio = rng.uniform(0.32, 0.38, size=n_products)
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
    p_conv[month_str == "2025-12"] *= 1.02
    p_conv[month_str == "2026-01"] *= 0.98
    p_conv[month_str == "2026-02"] *= 0.99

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
    """Trap 1: Mild 2.2% expected Oct->Nov dip (0.990x Oct, 0.968x Nov), non-significant vs Oct
    (p > 0.25) and with no sustained slump against Apr-Sep (p > 0.05).
    """
    oct_mask = (sessions["_month"] == "2026-10").to_numpy()
    nov_mask = (sessions["_month"] == "2026-11").to_numpy()

    # Honest expected relative drop of ~2.22% (0.968 / 0.990 = 0.9778), keeping both months near
    # the Apr-Sep baseline so no real slump hides behind the phantom crisis.
    oct_p = sessions.loc[oct_mask, "_p_conv"].to_numpy() * 0.990
    nov_p = sessions.loc[nov_mask, "_p_conv"].to_numpy() * 0.968

    sessions.loc[oct_mask, "_p_conv"] = oct_p
    sessions.loc[nov_mask, "_p_conv"] = nov_p
    sessions.loc[oct_mask, "converted"] = rng.random(int(oct_mask.sum())) < oct_p
    sessions.loc[nov_mask, "converted"] = rng.random(int(nov_mask.sum())) < nov_p


def plant_small_sample_mirage(sessions: pd.DataFrame, rng: np.random.Generator) -> None:
    """Trap 3: Partial campaign attribution with one tiny pilot (n=18) topping raw conversion.

    Campaigns 1-17 are attributed purely independently of `converted` from eligible sessions in
    each campaign's channel and flight window (zero outcome selection, zero attributed-vs-
    unattributed bias). Campaign 18 (`Alumni Pilot`, n=18) is the planted small-sample mirage
    with k=4 conversions (22.2% raw; p > 0.25 against Referral's own rate).
    """
    session_dates = pd.to_datetime(sessions["session_ts"]).dt.date.to_numpy()
    channels = sessions["channel"].to_numpy()
    converted = sessions["converted"].to_numpy()
    assigned = np.zeros(len(sessions), dtype=bool)
    campaign_ids = np.full(len(sessions), -1, dtype=np.int64)

    # Attribute campaigns 1-17 purely independently of `converted`, then the small-sample pilot.
    for cid, _, channel, _, start, end, target_n in (
        *reversed(CAMPAIGN_SPECS[:-1]),
        CAMPAIGN_SPECS[-1],
    ):
        eligible = (
            (~assigned) & (channels == channel) & (session_dates >= start) & (session_dates <= end)
        )
        if cid == 18:
            # Small-sample mirage pilot: n = 18 sessions, k = 4 conversions (22.2% raw).
            conv_idx = np.flatnonzero(eligible & converted)
            nonconv_idx = np.flatnonzero(eligible & (~converted))
            picked_conv = rng.choice(conv_idx, size=4, replace=False)
            picked_non = rng.choice(nonconv_idx, size=target_n - 4, replace=False)
            picked = np.concatenate([picked_conv, picked_non])
        else:
            # Purely outcome-independent random attribution from eligible sessions.
            eligible_idx = np.flatnonzero(eligible)
            n_pick = min(target_n, len(eligible_idx))
            picked = rng.choice(eligible_idx, size=n_pick, replace=False)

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
    """Build 1:1 fact_orders for converted sessions and assign customers + matching regions."""
    # Reserve last 6 customers as wholesale accounts for Trap 4 (no retail orders).
    retail_customers = customers.iloc[:-6]
    retail_ids = retail_customers["customer_id"].to_numpy(dtype=np.int32)
    retail_tiers = retail_customers["tier"].to_numpy()
    retail_regions = retail_customers["region"].to_numpy()

    # Higher-tier customers order more frequently (stationary across all 12 months).
    tier_freq = np.where(retail_tiers == "VIP", 5.2, np.where(retail_tiers == "Plus", 2.0, 1.0))
    tier_freq = tier_freq / tier_freq.sum()

    # Assign anonymous vs identified customers for unconverted sessions (~55% identified).
    # For every identified session, session.region equals the customer's region.
    n_sessions = len(sessions)
    sess_cust = np.full(n_sessions, -1, dtype=np.int64)
    sess_region = sessions["region"].to_numpy().copy()

    unconv_idx = np.flatnonzero(~sessions["converted"].to_numpy())
    id_mask = rng.random(len(unconv_idx)) < 0.55
    id_unconv_pos = rng.choice(len(retail_ids), size=int(id_mask.sum()), p=tier_freq)
    sess_cust[unconv_idx[id_mask]] = retail_ids[id_unconv_pos]
    sess_region[unconv_idx[id_mask]] = retail_regions[id_unconv_pos]

    # Converted sessions -> orders (all customers signed up before START_DATE, so no filtering
    # or reassignment drift can occur).
    conv_idx = np.flatnonzero(sessions["converted"].to_numpy())
    n_orders = len(conv_idx)
    conv_sessions = sessions.iloc[conv_idx]
    order_session_ts = conv_sessions["session_ts"].to_numpy()
    order_lag = rng.integers(120, 900, size=n_orders).astype("timedelta64[s]")
    order_ts = order_session_ts + order_lag

    chosen_pos = rng.choice(len(retail_ids), size=n_orders, p=tier_freq)
    order_customer_ids = retail_ids[chosen_pos]
    order_tiers = retail_tiers[chosen_pos]
    sess_cust[conv_idx] = order_customer_ids
    sess_region[conv_idx] = retail_regions[chosen_pos]

    sessions["customer_id"] = pd.Series(np.where(sess_cust > 0, sess_cust, pd.NA), dtype="Int64")
    sessions["region"] = sess_region

    # Smooth tier-stratified product & quantity selection (VIP > Plus > Standard).
    prod_prices = products["unit_price"].to_numpy(dtype=np.float64)
    prod_costs = products["unit_cost"].to_numpy(dtype=np.float64)
    prod_ids = products["product_id"].to_numpy(dtype=np.int32)

    tier_prod_weights: dict[str, np.ndarray] = {}
    for tier, exp in (("Standard", -0.40), ("Plus", 0.20), ("VIP", 1.15)):
        w = np.power(prod_prices, exp)
        tier_prod_weights[tier] = w / w.sum()

    prod_idx = np.empty(n_orders, dtype=np.int64)
    quantity = np.empty(n_orders, dtype=np.int32)
    for tier, qty_probs in (
        ("Standard", np.array([0.84, 0.13, 0.02, 0.01])),
        ("Plus", np.array([0.64, 0.25, 0.08, 0.03])),
        ("VIP", np.array([0.22, 0.36, 0.26, 0.16])),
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
    *,
    apply_basket_shift: bool = True,
) -> None:
    """Trap 4: Q3 mean AOV surges ~+18% from 6 wholesale orders while median AOV dips ~-4%.

    Wholesale accounts have varied pre-window signup dates, irregular non-monotonic quantities,
    exact catalog COGS (`quantity * unit_cost`), and negotiated B2B trade breaks in
    `discount_amount` (with `promo_code` NULL).
    """
    whale_customer_ids = customers["customer_id"].iloc[-6:].to_numpy(dtype=np.int32)
    whale_mask = customers["customer_id"].isin(whale_customer_ids)
    customers.loc[whale_mask, "is_wholesale"] = True
    customers.loc[whale_mask, "tier"] = "VIP"
    # Give the 6 wholesale accounts distinct pre-window tenure spanning ~1.2 to 3.4 years.
    whale_tenures = rng.integers(430, 1240, size=6)
    ref_ts = pd.Timestamp(TENURE_REF_DATE)
    customers.loc[whale_mask, "signup_date"] = (
        ref_ts - pd.to_timedelta(whale_tenures, unit="D")
    ).date
    whale_regions = customers.set_index("customer_id").loc[whale_customer_ids, "region"].to_numpy()

    order_months = pd.to_datetime(orders["order_ts"]).dt.strftime("%Y-%m").to_numpy()
    q3_mask = np.isin(order_months, ("2026-07", "2026-08", "2026-09"))
    q3_indices = np.flatnonzero(q3_mask)

    # Stable mergesort for deterministic rank ordering when product prices tie (N1).
    prod_order = np.argsort(products["unit_price"].to_numpy(), kind="mergesort")
    prod_prices = products["unit_price"].to_numpy(dtype=np.float64)
    prod_costs = products["unit_cost"].to_numpy(dtype=np.float64)
    prod_ids = products["product_id"].to_numpy(dtype=np.int32)
    id_to_rank = {int(prod_ids[idx]): rank for rank, idx in enumerate(prod_order)}

    # Genuine Q3 retail basket compression (~4% lower median as Paid Social brings smaller carts).
    if apply_basket_shift:
        shift_mask = rng.random(len(q3_indices)) < 0.125
        shifted_orders = q3_indices[shift_mask]
        for oi in shifted_orders:
            cur_rank = id_to_rank[int(orders.at[oi, "product_id"])]
            new_rank = max(0, cur_rank - int(rng.integers(5, 16)))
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

    # Irregular, non-monotonic quantities totaling ~$58k-$64k gross_revenue across 6 orders.
    high_prod_candidates = prod_order[-20:]
    whale_quantities = np.array([88, 55, 110, 65, 95, 60], dtype=np.int32)
    trade_discounts = rng.uniform(0.38, 0.44, size=6)
    sess_id_to_idx = pd.Series(sessions.index.to_numpy(), index=sessions["session_id"].to_numpy())

    for k, oi in enumerate(whale_order_pos):
        p_pos = int(rng.choice(high_prod_candidates))
        qty = int(whale_quantities[k])
        unit_p = float(prod_prices[p_pos])
        unit_c = float(prod_costs[p_pos])
        rev = round(qty * unit_p, 2)
        cost = round(qty * unit_c, 2)
        disc = round(float(trade_discounts[k]) * rev, 2)
        cid = int(whale_customer_ids[k])

        orders.at[oi, "customer_id"] = cid
        orders.at[oi, "product_id"] = int(prod_ids[p_pos])
        orders.at[oi, "quantity"] = qty
        orders.at[oi, "gross_revenue"] = rev
        orders.at[oi, "discount_amount"] = disc
        orders.at[oi, "promo_code"] = pd.NA
        orders.at[oi, "cogs"] = cost
        orders.at[oi, "net_margin"] = round(rev - disc - cost, 2)

        sid = int(orders.at[oi, "session_id"])
        s_idx = int(sess_id_to_idx[sid])
        sessions.at[s_idx, "customer_id"] = cid
        sessions.at[s_idx, "region"] = str(whale_regions[k])


def plant_confounded_promo(
    customers: pd.DataFrame,
    orders: pd.DataFrame,
    rng: np.random.Generator,
) -> None:
    """Trap 5: SAVE20 goes disproportionately to VIPs (naive LTV and naive net margin higher,
    controlled net margin effect strongly negative).
    """
    cust_lookup = customers.set_index("customer_id")
    order_tiers = cust_lookup.loc[orders["customer_id"], "tier"].to_numpy()
    order_wholesale = cust_lookup.loc[orders["customer_id"], "is_wholesale"].to_numpy()

    promo_prob = np.where(
        order_wholesale,
        0.0,
        np.where(order_tiers == "VIP", 0.64, np.where(order_tiers == "Plus", 0.14, 0.06)),
    )
    used_promo = rng.random(len(orders)) < promo_prob

    gross = orders["gross_revenue"].to_numpy(dtype=np.float64)
    cogs = orders["cogs"].to_numpy(dtype=np.float64)
    existing_disc = orders["discount_amount"].to_numpy(dtype=np.float64)
    # Preserve B2B trade discounts on wholesale orders (where used_promo is False).
    discount = np.where(used_promo, np.round(0.20 * gross, 2), existing_disc)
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
    measured["t5_naive_promo_p"] = float(naive.pvalues["promo"])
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


def _generate_tables(*, apply_q3_basket_shift: bool = True) -> dict[str, pd.DataFrame]:
    """Generate all NovaCart star-schema DataFrames deterministically from SEED."""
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
    plant_whale_skew(
        customers,
        products,
        sessions,
        orders,
        rng_t4,
        apply_basket_shift=apply_q3_basket_shift,
    )
    plant_confounded_promo(customers, orders, rng_t5)
    plant_mobile_latency_changepoint(sessions)

    return {
        "dim_customers": customers.sort_values("customer_id", kind="mergesort"),
        "dim_campaigns": campaigns.sort_values("campaign_id", kind="mergesort"),
        "dim_products": products.sort_values("product_id", kind="mergesort"),
        "fact_sessions": sessions.drop(columns=["_p_conv", "_month"]).sort_values(
            "session_id", kind="mergesort"
        ),
        "fact_orders": orders.sort_values("order_id", kind="mergesort"),
    }


def build(path: Path) -> dict[str, float]:
    """Generate the deterministic NovaCart DuckDB at `path` and return measured trap stats.

    Writes to a temporary database file in the same directory and atomically replaces `path`
    only after all tables, views, and trap measurements succeed (N5).
    """
    db_path = Path(path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = db_path.parent / f".{db_path.name}.{uuid.uuid4().hex}.tmp"
    tmp_wal = tmp_path.with_name(tmp_path.name + ".wal")

    tables = _generate_tables(apply_q3_basket_shift=True)
    schema_sql = (SQL_DIR / "01_schema.sql").read_text(encoding="utf-8")
    views_sql = (SQL_DIR / "02_semantic_views.sql").read_text(encoding="utf-8")

    try:
        conn = duckdb.connect(str(tmp_path))
        try:
            conn.execute(schema_sql)
            for table_name in (
                "dim_customers",
                "dim_campaigns",
                "dim_products",
                "fact_sessions",
                "fact_orders",
            ):
                reg_name = f"_{table_name}"
                conn.register(reg_name, tables[table_name])
                conn.execute(f"INSERT INTO {table_name} SELECT * FROM {reg_name}")
                conn.unregister(reg_name)

            conn.execute(views_sql)
            measured = measure_traps(conn)
        finally:
            conn.close()

        os.replace(tmp_path, db_path)
        wal = db_path.with_name(db_path.name + ".wal")
        if wal.exists():
            wal.unlink()
        return measured
    finally:
        for leftover in (tmp_path, tmp_wal):
            if leftover.exists():
                leftover.unlink()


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
