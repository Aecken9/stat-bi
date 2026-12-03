-- NovaCart E-Commerce & Digital Marketing Star Schema (DuckDB)
-- Spec: docs/contracts/DATA_SPEC.md

CREATE TABLE dim_customers (
    customer_id INTEGER PRIMARY KEY,
    signup_date DATE NOT NULL,
    region VARCHAR NOT NULL,
    tier VARCHAR NOT NULL,
    is_wholesale BOOLEAN NOT NULL
);

CREATE TABLE dim_campaigns (
    campaign_id INTEGER PRIMARY KEY,
    campaign_name VARCHAR NOT NULL,
    channel VARCHAR NOT NULL,
    monthly_spend DECIMAL(12, 2) NOT NULL,
    start_date DATE NOT NULL,
    end_date DATE NOT NULL
);

CREATE TABLE dim_products (
    product_id INTEGER PRIMARY KEY,
    category VARCHAR NOT NULL,
    unit_price DECIMAL(10, 2) NOT NULL,
    unit_cost DECIMAL(10, 2) NOT NULL
);

CREATE TABLE fact_sessions (
    session_id BIGINT PRIMARY KEY,
    session_ts TIMESTAMP NOT NULL,
    customer_id INTEGER REFERENCES dim_customers (customer_id),
    campaign_id INTEGER REFERENCES dim_campaigns (campaign_id),
    channel VARCHAR NOT NULL,
    device VARCHAR NOT NULL,
    region VARCHAR NOT NULL,
    checkout_latency_ms INTEGER NOT NULL,
    converted BOOLEAN NOT NULL
);

CREATE TABLE fact_orders (
    order_id BIGINT PRIMARY KEY,
    session_id BIGINT NOT NULL UNIQUE REFERENCES fact_sessions (session_id),
    customer_id INTEGER NOT NULL REFERENCES dim_customers (customer_id),
    campaign_id INTEGER REFERENCES dim_campaigns (campaign_id),
    product_id INTEGER NOT NULL REFERENCES dim_products (product_id),
    order_ts TIMESTAMP NOT NULL,
    quantity INTEGER NOT NULL,
    gross_revenue DECIMAL(12, 2) NOT NULL,
    discount_amount DECIMAL(12, 2) NOT NULL,
    promo_code VARCHAR,
    cogs DECIMAL(12, 2) NOT NULL,
    net_margin DECIMAL(12, 2) NOT NULL
);
