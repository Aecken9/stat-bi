-- NovaCart Governed Semantic Views (DuckDB, schema: main)
-- Spec: docs/contracts/DATA_SPEC.md
-- All dashboard and Stat Lab queries read from these views, never base tables directly.

CREATE OR REPLACE VIEW main.vw_daily_kpis AS
SELECT
    CAST(s.session_ts AS DATE) AS date,
    COUNT(s.session_id) AS sessions,
    COUNT(o.order_id) AS orders,
    CAST(COUNT(o.order_id) AS DOUBLE) / NULLIF(COUNT(s.session_id), 0) AS conversion_rate,
    COALESCE(SUM(CAST(o.gross_revenue AS DOUBLE)), 0.0) AS revenue,
    COALESCE(SUM(CAST(o.gross_revenue AS DOUBLE)) / NULLIF(COUNT(o.order_id), 0), 0.0) AS aov,
    COALESCE(SUM(CAST(o.net_margin AS DOUBLE)), 0.0) AS net_margin
FROM main.fact_sessions AS s
LEFT JOIN main.fact_orders AS o
    ON o.session_id = s.session_id
GROUP BY CAST(s.session_ts AS DATE)
ORDER BY date;

CREATE OR REPLACE VIEW main.vw_monthly_kpis AS
SELECT
    CAST(date_trunc('month', s.session_ts) AS DATE) AS month,
    COUNT(s.session_id) AS sessions,
    COUNT(o.order_id) AS orders,
    CAST(COUNT(o.order_id) AS DOUBLE) / NULLIF(COUNT(s.session_id), 0) AS conversion_rate,
    COALESCE(SUM(CAST(o.gross_revenue AS DOUBLE)), 0.0) AS revenue,
    COALESCE(SUM(CAST(o.gross_revenue AS DOUBLE)) / NULLIF(COUNT(o.order_id), 0), 0.0) AS aov,
    COALESCE(SUM(CAST(o.net_margin AS DOUBLE)), 0.0) AS net_margin
FROM main.fact_sessions AS s
LEFT JOIN main.fact_orders AS o
    ON o.session_id = s.session_id
GROUP BY CAST(date_trunc('month', s.session_ts) AS DATE)
ORDER BY month;

CREATE OR REPLACE VIEW main.vw_channel_funnel AS
WITH months AS (
    SELECT DISTINCT CAST(date_trunc('month', session_ts) AS DATE) AS month
    FROM main.fact_sessions
),
channels AS (
    SELECT DISTINCT channel
    FROM main.fact_sessions
),
grid AS (
    SELECT c.channel, m.month
    FROM channels AS c
    CROSS JOIN months AS m
),
session_agg AS (
    SELECT
        s.channel,
        CAST(date_trunc('month', s.session_ts) AS DATE) AS month,
        COUNT(s.session_id) AS sessions,
        COUNT(o.order_id) AS orders,
        COALESCE(SUM(CAST(o.gross_revenue AS DOUBLE)), 0.0) AS revenue,
        COALESCE(SUM(CAST(o.net_margin AS DOUBLE)), 0.0) AS net_margin
    FROM main.fact_sessions AS s
    LEFT JOIN main.fact_orders AS o
        ON o.session_id = s.session_id
    GROUP BY s.channel, CAST(date_trunc('month', s.session_ts) AS DATE)
),
spend_agg AS (
    SELECT
        g.channel,
        g.month,
        COALESCE(SUM(CAST(c.monthly_spend AS DOUBLE)), 0.0) AS spend
    FROM grid AS g
    LEFT JOIN main.dim_campaigns AS c
        ON c.channel = g.channel
        AND c.start_date <= last_day(g.month)
        AND c.end_date >= g.month
    GROUP BY g.channel, g.month
)
SELECT
    g.channel,
    g.month,
    COALESCE(sa.sessions, 0) AS sessions,
    COALESCE(sa.orders, 0) AS orders,
    CAST(COALESCE(sa.orders, 0) AS DOUBLE) / NULLIF(COALESCE(sa.sessions, 0), 0) AS conversion_rate,
    COALESCE(sa.revenue, 0.0) AS revenue,
    COALESCE(sa.net_margin, 0.0) AS net_margin,
    sp.spend
FROM grid AS g
LEFT JOIN session_agg AS sa
    ON sa.channel = g.channel
    AND sa.month = g.month
INNER JOIN spend_agg AS sp
    ON sp.channel = g.channel
    AND sp.month = g.month
ORDER BY g.month, g.channel;

CREATE OR REPLACE VIEW main.vw_campaign_performance AS
WITH session_agg AS (
    SELECT
        s.campaign_id,
        COUNT(s.session_id) AS sessions,
        COUNT(o.order_id) AS orders,
        COALESCE(SUM(CAST(o.gross_revenue AS DOUBLE)), 0.0) AS revenue,
        COALESCE(SUM(CAST(o.net_margin AS DOUBLE)), 0.0) AS net_margin
    FROM main.fact_sessions AS s
    LEFT JOIN main.fact_orders AS o
        ON o.session_id = s.session_id
    WHERE s.campaign_id IS NOT NULL
    GROUP BY s.campaign_id
),
campaign_spend AS (
    SELECT
        c.campaign_id,
        c.campaign_name,
        c.channel,
        c.start_date,
        c.end_date,
        CAST(c.monthly_spend AS DOUBLE) AS monthly_spend,
        CAST(c.monthly_spend AS DOUBLE)
        * (date_diff('month', date_trunc('month', c.start_date), date_trunc('month', c.end_date)) + 1)
            AS spend
    FROM main.dim_campaigns AS c
)
SELECT
    cs.campaign_id,
    cs.campaign_name,
    cs.channel,
    cs.start_date,
    cs.end_date,
    COALESCE(sa.sessions, 0) AS sessions,
    COALESCE(sa.orders, 0) AS orders,
    CAST(COALESCE(sa.orders, 0) AS DOUBLE) / NULLIF(COALESCE(sa.sessions, 0), 0) AS conversion_rate,
    cs.spend,
    COALESCE(sa.revenue, 0.0) AS revenue,
    COALESCE(sa.net_margin, 0.0) AS net_margin,
    CASE
        WHEN cs.spend > 0 THEN (COALESCE(sa.revenue, 0.0) - cs.spend) / cs.spend
        ELSE 0.0
    END AS roi,
    cs.monthly_spend
FROM campaign_spend AS cs
LEFT JOIN session_agg AS sa
    ON sa.campaign_id = cs.campaign_id
ORDER BY cs.campaign_id;

CREATE OR REPLACE VIEW main.vw_order_values AS
SELECT
    o.order_id,
    o.session_id,
    o.customer_id,
    o.campaign_id,
    o.product_id,
    p.category,
    o.order_ts,
    o.quantity,
    o.gross_revenue,
    o.discount_amount,
    o.cogs,
    o.net_margin,
    o.promo_code,
    c.is_wholesale,
    s.channel,
    s.device,
    s.region,
    c.tier
FROM main.fact_orders AS o
INNER JOIN main.dim_customers AS c
    ON c.customer_id = o.customer_id
INNER JOIN main.fact_sessions AS s
    ON s.session_id = o.session_id
INNER JOIN main.dim_products AS p
    ON p.product_id = o.product_id
ORDER BY o.order_id;

CREATE OR REPLACE VIEW main.vw_customer_ltv AS
WITH order_agg AS (
    SELECT
        o.customer_id,
        COUNT(o.order_id) AS order_count,
        COALESCE(SUM(CAST(o.gross_revenue AS DOUBLE)), 0.0) AS lifetime_revenue,
        COALESCE(SUM(CAST(o.net_margin AS DOUBLE)), 0.0) AS lifetime_net_margin,
        BOOL_OR(o.promo_code = 'SAVE20') AS used_promo
    FROM main.fact_orders AS o
    GROUP BY o.customer_id
)
SELECT
    c.customer_id,
    c.signup_date,
    c.region,
    c.tier,
    c.is_wholesale,
    date_diff('day', c.signup_date, DATE '2026-11-30') AS tenure_days,
    COALESCE(oa.order_count, 0) AS order_count,
    COALESCE(oa.lifetime_revenue, 0.0) AS lifetime_revenue,
    COALESCE(oa.lifetime_net_margin, 0.0) AS lifetime_net_margin,
    COALESCE(oa.used_promo, FALSE) AS used_promo
FROM main.dim_customers AS c
LEFT JOIN order_agg AS oa
    ON oa.customer_id = c.customer_id
ORDER BY c.customer_id;

CREATE OR REPLACE VIEW main.vw_mobile_latency_daily AS
SELECT
    CAST(s.session_ts AS DATE) AS date,
    s.device,
    COUNT(s.session_id) AS sessions,
    AVG(CAST(s.checkout_latency_ms AS DOUBLE)) AS avg_checkout_latency_ms,
    QUANTILE_CONT(CAST(s.checkout_latency_ms AS DOUBLE), 0.75) AS p75_checkout_latency_ms,
    QUANTILE_CONT(CAST(s.checkout_latency_ms AS DOUBLE), 0.95) AS p95_checkout_latency_ms
FROM main.fact_sessions AS s
GROUP BY CAST(s.session_ts AS DATE), s.device
ORDER BY date, device;

CREATE OR REPLACE VIEW main.vw_sessions AS
SELECT
    s.session_id,
    s.session_ts,
    CAST(s.session_ts AS DATE) AS date,
    CAST(date_trunc('month', s.session_ts) AS DATE) AS month,
    s.customer_id,
    c.tier,
    COALESCE(c.is_wholesale, FALSE) AS is_wholesale,
    s.campaign_id,
    s.channel,
    s.device,
    s.region,
    s.checkout_latency_ms,
    s.converted,
    o.order_id,
    o.product_id,
    o.quantity,
    o.gross_revenue,
    o.discount_amount,
    o.promo_code,
    o.cogs,
    o.net_margin,
    strftime(s.session_ts, '%Y') || '-Q' || CAST(quarter(s.session_ts) AS VARCHAR) AS quarter,
    date_diff('day', c.signup_date, DATE '2026-11-30') AS tenure_days,
    camp.campaign_name
FROM main.fact_sessions AS s
LEFT JOIN main.dim_customers AS c
    ON c.customer_id = s.customer_id
LEFT JOIN main.fact_orders AS o
    ON o.session_id = s.session_id
LEFT JOIN main.dim_campaigns AS camp
    ON camp.campaign_id = s.campaign_id
ORDER BY s.session_id;

CREATE OR REPLACE VIEW main.vw_dataset_row_counts AS
SELECT 'dim_customers' AS table_name, COUNT(*) AS row_count FROM main.dim_customers
UNION ALL
SELECT 'dim_campaigns' AS table_name, COUNT(*) AS row_count FROM main.dim_campaigns
UNION ALL
SELECT 'dim_products' AS table_name, COUNT(*) AS row_count FROM main.dim_products
UNION ALL
SELECT 'fact_sessions' AS table_name, COUNT(*) AS row_count FROM main.fact_sessions
UNION ALL
SELECT 'fact_orders' AS table_name, COUNT(*) AS row_count FROM main.fact_orders;
