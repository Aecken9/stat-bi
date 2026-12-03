# DATA_SPEC — NovaCart schema & planted-trap acceptance criteria

**Owner:** orchestrator. Lanes change this only through a Contract Change Request in BOARD.md.
**Consumers:** L-DATA (implements), L-TRAPTEST (writes tests from it), L-API, L-STATS.

## Global
- Period: `2025-12-01` to `2026-11-30` (12 full months; "latest month" = 2026-11; Q3 = Jul–Sep 2026).
- Seed: `SEED = 20261203`, via `numpy.random.default_rng(SEED)`. Same seed ⇒ identical table contents (the `.duckdb` file bytes may differ: DuckDB writes a per-file header).
- Output: `backend/data/novacart.duckdb` (git-ignored; rebuilt by `python -m app.db.seed_novacart`).
- Sizes (±5%): sessions ≈ 60,000 · orders ≈ 7,500 · customers ≈ 4,500 · campaigns = 18 · regions = 6 · products ≈ 120.

## Tables (`sql/01_schema.sql`)

### dim_customers
| column | type | notes |
|---|---|---|
| customer_id | INTEGER PK | |
| signup_date | DATE | drives `tenure_days` |
| region | VARCHAR | 6 values: `Northeast, Southeast, Midwest, Southwest, West, Pacific NW` |
| tier | VARCHAR | `Standard`, `Plus`, `VIP` (VIP ≈ 10%) |
| is_wholesale | BOOLEAN | exactly the accounts behind the 6 whale orders (trap 4) |

### dim_campaigns
| column | type | notes |
|---|---|---|
| campaign_id | INTEGER PK | 18 rows |
| campaign_name | VARCHAR | |
| channel | VARCHAR | `Organic Search, Paid Search, Paid Social, Email, Referral, Direct` |
| monthly_spend | DECIMAL(12,2) | total spend rises QoQ (trap 2) |
| start_date / end_date | DATE | |

### dim_products
| column | type | notes |
|---|---|---|
| product_id | INTEGER PK | |
| category | VARCHAR | ~6 categories |
| unit_price, unit_cost | DECIMAL(10,2) | |

### fact_sessions
| column | type | notes |
|---|---|---|
| session_id | BIGINT PK | |
| session_ts | TIMESTAMP | |
| customer_id | INTEGER FK, nullable | anonymous sessions allowed |
| campaign_id | INTEGER FK, nullable | null ⇒ no campaign. Always null for Direct; any other channel may also have unattributed (null) sessions, so campaign totals need not equal channel totals |
| channel | VARCHAR | denormalized for speed |
| device | VARCHAR | `desktop, mobile, tablet` |
| region | VARCHAR | |
| checkout_latency_ms | INTEGER | mobile changepoint lives here |
| converted | BOOLEAN | true iff a fact_orders row references the session |

### fact_orders
| column | type | notes |
|---|---|---|
| order_id | BIGINT PK | |
| session_id | BIGINT FK unique | converts_to (1:0..1) |
| customer_id | INTEGER FK | |
| campaign_id | INTEGER FK nullable | |
| product_id | INTEGER FK | primary product (keep it single-product for simplicity) |
| order_ts | TIMESTAMP | |
| quantity | INTEGER | |
| gross_revenue | DECIMAL(12,2) | |
| discount_amount | DECIMAL(12,2) | |
| promo_code | VARCHAR nullable | `SAVE20` = the 20% promo of trap 5 |
| cogs | DECIMAL(12,2) | |
| net_margin | DECIMAL(12,2) | `gross_revenue - discount_amount - cogs` |

## Semantic views (`sql/02_semantic_views.sql`)
Minimum set (more welcome): `vw_daily_kpis`, `vw_monthly_kpis`, `vw_channel_funnel` (by channel × month),
`vw_campaign_performance`, `vw_order_values`, `vw_customer_ltv`, `vw_mobile_latency_daily`.
All dashboard queries must go through views, not base tables (the "governed SQL layer").
Every `vw_*` object is a real view in schema `main`.

### Columns the acceptance tests read (views may have more)
| view | columns | rows |
|---|---|---|
| `vw_monthly_kpis` | `month, sessions, orders` | one per month |
| `vw_channel_funnel` | `channel, month, sessions, orders, spend` | one per channel × month: all 6 channels, all 12 months |
| `vw_campaign_performance` | `campaign_id, sessions, orders` | one per campaign |
| `vw_order_values` | `order_id, customer_id, order_ts, gross_revenue, net_margin, promo_code, is_wholesale` | one per order |
| `vw_customer_ltv` | `customer_id, tier, tenure_days, lifetime_revenue` | one per customer, including those with no orders |
| `vw_mobile_latency_daily` | `date, device, avg_checkout_latency_ms` | one per day, all 365 days, at least `mobile` and `desktop` |

`month` and `date` are DATE (`month` = first day of the month). Sessions and orders in
`vw_channel_funnel` sum exactly to `vw_monthly_kpis` month by month, so both views assign each order to
the same month. `spend` is never null: the sum of `monthly_spend` over that channel's campaigns whose
`start_date`–`end_date` range touches the month (no proration; every campaign needs an `end_date`),
0 if none.
`tenure_days` is measured to the fixed date `2026-11-30`, never `CURRENT_DATE`.

## Planted traps: acceptance criteria
`backend/tests/test_traps.py` asserts each of these against the generated DB. **The data lane is done
only when every assertion passes.**

| # | Trap | Assertion (computed from the views) |
|---|---|---|
| T1 | Phantom Crisis | Conversion 2026-11 vs 2026-10: relative drop between 4% and 8%; two-proportion z-test **p > 0.25** |
| T2 | Simpson's Paradox | Overall conversion Q3 2026 < Q2 2026, **and** conversion rate rises Q2→Q3 in **all 6** channels; Paid Social session share rises ≥ 8 pp; total campaign spend Q3 > Q2; Kitagawa mix effect < 0 and rate effect > 0 |
| T3 | Small-Sample Mirage | One campaign with 14 ≤ n_sessions ≤ 22 has the **highest raw conversion** of the 18; after Beta-Binomial EB shrinkage it ranks between 6th and 13th; two-sided exact binomial test of each campaign vs. the pooled rate (conversions / sessions over the 18 campaigns), BH-FDR at q = 0.05 ⇒ **0 of 18** significant |
| T4 | Whale Skew | Q3 vs Q2: mean AOV +15% to +21%; median AOV −2% to −6%; exactly 6 orders from `is_wholesale` customers in Q3; Q3 order-value skewness γ₁ > 3 |
| T5 | Confounded Promo | Naive: mean customer LTV of `SAVE20` users > non-users. OLS `net_margin ~ promo + tenure_days + C(tier)`: promo coef **< 0** with p < 0.05; promo share among VIP ≥ 3× among Standard; all VIFs < 5 |
| T6 | Mobile latency changepoint | `vw_mobile_latency_daily` has a single level shift of +15% to +30% on a date in 2026-08 (±7 days); desktop has none; CUSUM on the residuals of a **non-robust** STL (`period=7, robust=False`) finds it within ±7 days |

### How the tests read the table
- **T3 shrinkage:** Beta(α, β) fitted by maximum likelihood on the beta-binomial marginal of the 18
  campaigns, with κ = α + β bounded to [1e-2, 1e6] and a cancellation-safe log-likelihood;
  shrunk rate = (α + k) / (α + β + n). `services/modeling.py` uses the same estimator.
- **T4:** order value = `gross_revenue`.
- **T5:** a `SAVE20` user has at least one `SAVE20` order; the naive LTV comparison covers purchasers only;
  the OLS and the promo share by tier are per order.
- **T6:** STL is statsmodels `STL(period=7, robust=False)` with the default seasonal window (7). The
  reference step is a least-squares fit with day-of-week effects and a linear trend, sized relative to the
  mean before it. CUSUM dates the new level from the day after |S_t| peaks. "Single" and "none" mean no
  further mobile step and no desktop step of 7.5% or more (searched at least 21 days from the year's ends
  and 7 days from the first step); a further mobile step is sized against the mean before the first step.

Implementation hint: generate a "clean" baseline first, then apply each trap as a separate, named
function (`plant_phantom_crisis(df, rng)`, ...) so each one is testable and tunable on its own.
Traps 1, 2, and 3 interact through conversion; tune T2 first, then T1, then T3.
Keep per-campaign session counts bounded (partial attribution or short flights): a large campaign in a
low-converting channel such as Paid Social would be significant against the pooled rate and break T3.
Why T6 says non-robust: a robust STL can bend its trend around the step and move the residual CUSUM
peak outside the ±7-day window.
