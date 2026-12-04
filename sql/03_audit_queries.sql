-- NovaCart Governed Blindspot Audit Queries (DuckDB)
-- Loaded by backend/app/services/bi_queries.py using Python (never DuckDB file I/O).
--
-- Format:
--   -- name: <query_id>
--   -- label: <human-readable label for SQL Inspector>
--   <SQL reading only governed vw_* views>
--
-- Filter markers:
--   /* WHERE */        replaced with "WHERE <predicates>" (or empty when unfiltered)
--   /* AND_FILTERS */  replaced with "AND <predicates>"   (or empty when unfiltered)
-- Every filter value is bound via ? placeholders; never interpolated as SQL text.

-- name: promo_share_by_tier
-- label: Promo order share by customer tier
SELECT
    tier,
    CAST(COUNT(order_id) AS BIGINT) AS orders,
    CAST(SUM(CASE WHEN promo_code = 'SAVE20' THEN 1 ELSE 0 END) AS BIGINT) AS promo_orders,
    100.0 * SUM(CASE WHEN promo_code = 'SAVE20' THEN 1 ELSE 0 END) / NULLIF(COUNT(order_id), 0)
        AS promo_share_pct
FROM vw_sessions
WHERE order_id IS NOT NULL
  AND tier IS NOT NULL
  /* AND_FILTERS */
GROUP BY tier
ORDER BY
    CASE tier
        WHEN 'Standard' THEN 1
        WHEN 'Plus' THEN 2
        WHEN 'VIP' THEN 3
        ELSE 4
    END,
    tier;

-- name: wholesale_quarter_summary
-- label: Wholesale vs retail order summary by quarter
SELECT
    quarter,
    CAST(COUNT(order_id) AS BIGINT) AS total_orders,
    CAST(SUM(CASE WHEN is_wholesale THEN 1 ELSE 0 END) AS BIGINT) AS wholesale_orders,
    COALESCE(SUM(CAST(gross_revenue AS DOUBLE)), 0.0) AS total_revenue,
    COALESCE(SUM(CASE WHEN is_wholesale THEN CAST(gross_revenue AS DOUBLE) ELSE 0.0 END), 0.0)
        AS wholesale_revenue,
    COALESCE(
        100.0 * SUM(CASE WHEN is_wholesale THEN CAST(gross_revenue AS DOUBLE) ELSE 0.0 END)
        / NULLIF(SUM(CAST(gross_revenue AS DOUBLE)), 0.0),
        0.0
    ) AS wholesale_revenue_share_pct,
    AVG(CAST(gross_revenue AS DOUBLE)) AS mean_all,
    MEDIAN(CAST(gross_revenue AS DOUBLE)) AS median_all,
    AVG(CAST(gross_revenue AS DOUBLE)) FILTER (WHERE NOT is_wholesale) AS mean_excl_wholesale
FROM vw_sessions
WHERE order_id IS NOT NULL
  /* AND_FILTERS */
GROUP BY quarter
ORDER BY quarter;

-- name: mobile_vs_desktop_latency_daily
-- label: Daily checkout latency: mobile vs desktop
SELECT
    date,
    device,
    CAST(COUNT(session_id) AS BIGINT) AS sessions,
    AVG(CAST(checkout_latency_ms AS DOUBLE)) AS avg_checkout_latency_ms
FROM vw_sessions
WHERE device IN ('mobile', 'desktop')
  /* AND_FILTERS */
GROUP BY date, device
ORDER BY date, device;

-- name: promo_confounding_frame
-- label: Order-level promo confounding frame
SELECT
    order_id,
    date,
    quarter,
    CAST(gross_revenue AS DOUBLE) AS gross_revenue,
    CAST(net_margin AS DOUBLE) AS net_margin,
    COALESCE(promo_code = 'SAVE20', FALSE) AS promo,
    tenure_days,
    tier,
    is_wholesale
FROM vw_sessions
WHERE order_id IS NOT NULL
  /* AND_FILTERS */
ORDER BY order_id;

-- name: monthly_conversion_audit
-- label: Monthly conversion and KPI audit
SELECT
    month,
    strftime(month, '%Y-%m') AS period,
    CAST(COUNT(session_id) AS BIGINT) AS sessions,
    CAST(COUNT(order_id) AS BIGINT) AS orders,
    COALESCE(100.0 * COUNT(order_id) / NULLIF(COUNT(session_id), 0), 0.0) AS conversion_pct,
    COALESCE(SUM(CAST(gross_revenue AS DOUBLE)), 0.0) AS revenue,
    COALESCE(SUM(CAST(net_margin AS DOUBLE)), 0.0) AS net_margin
FROM vw_sessions
/* WHERE */
GROUP BY month
ORDER BY month;

-- name: campaign_conversion_audit
-- label: Campaign conversion audit
SELECT
    campaign_id,
    campaign_name,
    channel,
    CAST(COUNT(session_id) AS BIGINT) AS sessions,
    CAST(COUNT(order_id) AS BIGINT) AS orders,
    COALESCE(100.0 * COUNT(order_id) / NULLIF(COUNT(session_id), 0), 0.0) AS conversion_pct
FROM vw_sessions
WHERE campaign_id IS NOT NULL
  /* AND_FILTERS */
GROUP BY campaign_id, campaign_name, channel
ORDER BY conversion_pct DESC, campaign_id ASC;
