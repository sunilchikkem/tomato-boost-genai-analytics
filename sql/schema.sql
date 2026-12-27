PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS dim_analysis_week (
    analysis_week INTEGER PRIMARY KEY,
    week_start TEXT NOT NULL,
    week_end TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS dim_city (
    city_id INTEGER PRIMARY KEY,
    city_name TEXT NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS dim_date (
    date_key TEXT PRIMARY KEY,
    analysis_week INTEGER NOT NULL,
    iso_week INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS dim_restaurant (
    restaurant_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    city_id INTEGER NOT NULL REFERENCES dim_city(city_id),
    cuisine TEXT NOT NULL,
    rating REAL NOT NULL,
    avg_item_price REAL NOT NULL,
    onboarded_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS dim_campaign (
    campaign_id TEXT PRIMARY KEY,
    restaurant_id TEXT NOT NULL REFERENCES dim_restaurant(restaurant_id),
    city_id INTEGER NOT NULL REFERENCES dim_city(city_id),
    start_date TEXT NOT NULL REFERENCES dim_date(date_key),
    end_date TEXT NOT NULL REFERENCES dim_date(date_key),
    cpc_bid_inr REAL NOT NULL,
    daily_budget_inr REAL NOT NULL,
    objective TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS fact_orders (
    order_id TEXT PRIMARY KEY,
    restaurant_id TEXT NOT NULL REFERENCES dim_restaurant(restaurant_id),
    city_id INTEGER NOT NULL REFERENCES dim_city(city_id),
    date_key TEXT NOT NULL REFERENCES dim_date(date_key),
    customer_id TEXT,
    order_ts TEXT NOT NULL,
    platform TEXT NOT NULL,
    app_version TEXT NOT NULL,
    payment_method TEXT NOT NULL,
    status TEXT NOT NULL,
    items_value_inr REAL NOT NULL,
    delivery_fee_inr REAL NOT NULL,
    discount_inr REAL NOT NULL,
    gmv_inr REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS fact_ad_clicks (
    click_id TEXT PRIMARY KEY,
    restaurant_id TEXT NOT NULL REFERENCES dim_restaurant(restaurant_id),
    campaign_id TEXT NOT NULL REFERENCES dim_campaign(campaign_id),
    city_id INTEGER NOT NULL REFERENCES dim_city(city_id),
    date_key TEXT NOT NULL REFERENCES dim_date(date_key),
    customer_id TEXT NOT NULL,
    click_ts TEXT NOT NULL,
    cost_inr REAL NOT NULL,
    platform TEXT NOT NULL,
    valid_campaign_click INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS fact_ad_impressions (
    campaign_id TEXT NOT NULL REFERENCES dim_campaign(campaign_id),
    city_id INTEGER NOT NULL REFERENCES dim_city(city_id),
    date_key TEXT NOT NULL REFERENCES dim_date(date_key),
    impressions INTEGER NOT NULL,
    viewable_impressions INTEGER NOT NULL,
    valid_campaign_day INTEGER NOT NULL,
    PRIMARY KEY (campaign_id, date_key)
);

CREATE TABLE IF NOT EXISTS fact_attributed_orders (
    order_id TEXT PRIMARY KEY REFERENCES fact_orders(order_id),
    click_id TEXT NOT NULL REFERENCES fact_ad_clicks(click_id)
);

CREATE TABLE IF NOT EXISTS fact_calendar (
    city_id INTEGER NOT NULL REFERENCES dim_city(city_id),
    date_key TEXT NOT NULL REFERENCES dim_date(date_key),
    rain_mm REAL NOT NULL,
    is_festival INTEGER NOT NULL,
    festival_name TEXT,
    PRIMARY KEY (city_id, date_key)
);

CREATE TABLE IF NOT EXISTS fact_sessions (
    city_id INTEGER NOT NULL REFERENCES dim_city(city_id),
    date_key TEXT NOT NULL REFERENCES dim_date(date_key),
    platform TEXT NOT NULL,
    app_version TEXT NOT NULL,
    sessions INTEGER NOT NULL,
    PRIMARY KEY (city_id, date_key, platform, app_version)
);

CREATE TABLE IF NOT EXISTS fact_city_week (
    city_id INTEGER NOT NULL REFERENCES dim_city(city_id),
    analysis_week INTEGER NOT NULL REFERENCES dim_analysis_week(analysis_week),
    delivered_orders INTEGER NOT NULL,
    delivered_gmv_inr REAL NOT NULL,
    sessions INTEGER NOT NULL,
    valid_clicks INTEGER NOT NULL,
    valid_spend_inr REAL NOT NULL,
    impressions INTEGER NOT NULL,
    viewable_impressions INTEGER NOT NULL,
    attributed_orders INTEGER NOT NULL,
    attributed_gmv_inr REAL NOT NULL,
    mean_rain_mm REAL NOT NULL,
    festival_days INTEGER NOT NULL,
    PRIMARY KEY (city_id, analysis_week)
);

CREATE INDEX IF NOT EXISTS idx_attributed_click
    ON fact_attributed_orders (click_id);
CREATE INDEX IF NOT EXISTS idx_campaign_restaurant
    ON dim_campaign (restaurant_id);
CREATE INDEX IF NOT EXISTS idx_city_week_week
    ON fact_city_week (analysis_week);
CREATE INDEX IF NOT EXISTS idx_clicks_campaign_date
    ON fact_ad_clicks (campaign_id, date_key);
CREATE INDEX IF NOT EXISTS idx_clicks_customer_restaurant
    ON fact_ad_clicks (customer_id, restaurant_id);
CREATE INDEX IF NOT EXISTS idx_clicks_valid_city_date
    ON fact_ad_clicks (valid_campaign_click, city_id, date_key);
CREATE INDEX IF NOT EXISTS idx_clicks_valid_restaurant
    ON fact_ad_clicks (valid_campaign_click, restaurant_id);
CREATE INDEX IF NOT EXISTS idx_clicks_valid_restaurant_spend
    ON fact_ad_clicks (valid_campaign_click, restaurant_id, cost_inr);
CREATE INDEX IF NOT EXISTS idx_impressions_date
    ON fact_ad_impressions (date_key);
CREATE INDEX IF NOT EXISTS idx_impressions_valid_city_date
    ON fact_ad_impressions (valid_campaign_day, city_id, date_key);
CREATE INDEX IF NOT EXISTS idx_orders_city_date
    ON fact_orders (city_id, date_key);
CREATE INDEX IF NOT EXISTS idx_orders_restaurant_date
    ON fact_orders (restaurant_id, date_key);
CREATE INDEX IF NOT EXISTS idx_orders_status_date
    ON fact_orders (status, date_key);
CREATE INDEX IF NOT EXISTS idx_orders_status_gmv
    ON fact_orders (status, gmv_inr);
CREATE INDEX IF NOT EXISTS idx_sessions_city_date
    ON fact_sessions (city_id, date_key);

CREATE VIEW IF NOT EXISTS v_clicks AS
SELECT
    click.*,
    city.city_name,
    date_dim.analysis_week,
    date_dim.iso_week,
    restaurant.name AS restaurant_name,
    restaurant.cuisine
FROM fact_ad_clicks AS click
JOIN dim_city AS city USING (city_id)
JOIN dim_date AS date_dim USING (date_key)
JOIN dim_restaurant AS restaurant USING (restaurant_id);

CREATE VIEW IF NOT EXISTS v_orders AS
SELECT
    orders.*,
    city.city_name,
    date_dim.analysis_week,
    date_dim.iso_week,
    restaurant.name AS restaurant_name,
    restaurant.cuisine
FROM fact_orders AS orders
JOIN dim_city AS city USING (city_id)
JOIN dim_date AS date_dim USING (date_key)
JOIN dim_restaurant AS restaurant USING (restaurant_id);
