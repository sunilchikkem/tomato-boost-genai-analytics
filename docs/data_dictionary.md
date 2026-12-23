# Warehouse models and metric decisions

The prepared SQLite warehouse is a star schema. Dimension keys describe the
entities and dates; the fact tables retain their stated event or aggregate grain.
The SQL contract is in [`../sql/schema.sql`](../sql/schema.sql), and
[`../tests/test_warehouse.py`](../tests/test_warehouse.py) checks both the schema
constraints and the prepared data.

## Model dictionary

| Model | Grain / key | Meaning and important fields |
|---|---|---|
| `dim_city` | One row per `city_id` | Unique `city_name`; shared city lookup. |
| `dim_date` | One row per `date_key` | Calendar date, analysis week, and ISO week. Includes historical restaurant onboard dates; dates before the analysis period can have negative analysis-week numbers. |
| `dim_analysis_week` | One row per `analysis_week` | Reporting weeks 1–26, Monday through Sunday. Week 1 is 6–12 April 2026. |
| `dim_restaurant` | One row per `restaurant_id` | Restaurant attributes and its `city_id`. |
| `dim_campaign` | One row per `campaign_id` | Restaurant/city, inclusive start and end dates, CPC bid, daily budget, and objective. |
| `fact_orders` | One canonical order attempt per `order_id` | Status, timestamp, customer, restaurant/city, and monetary components. `customer_id` is nullable in source data. |
| `fact_ad_clicks` | One row per `click_id` | Paid click, cost, campaign, customer, and `valid_campaign_click` flag. |
| `fact_ad_impressions` | One campaign-day per `(campaign_id, date_key)` | Served and viewable impressions plus the `valid_campaign_day` flag. |
| `fact_attributed_orders` | At most one assigned click per `order_id` | The delivered order's eligible last click; order and click IDs reference their facts. |
| `fact_sessions` | One city/date/platform/app-version row | Session count at the source reporting grain. |
| `fact_calendar` | One city/date row | Rainfall and festival indicators/name. Festival name is nullable on non-festival days. |
| `fact_city_week` | One city/analysis-week row | Dashboard mart aggregating delivered orders/GMV, sessions, valid ad activity, attributed orders/GMV, rainfall, and festival days. |
| `v_orders` | One row per `fact_orders` row | Order fact enriched with city, date, and restaurant descriptors. |
| `v_clicks` | One row per `fact_ad_clicks` row | Click fact enriched with city, date, and restaurant descriptors. |

## Column dictionary

Fields are required unless marked nullable. IDs are source identifiers unless
noted as surrogate keys; dates use ISO `YYYY-MM-DD` strings and timestamps retain
their source ISO timestamp.

| Model | Column | Definition |
|---|---|---|
| `dim_analysis_week` | `analysis_week` | Reporting-week key. |
| `dim_analysis_week` | `week_start`, `week_end` | Inclusive Monday and Sunday dates for the reporting week. |
| `dim_city` | `city_id` | Integer surrogate city key. |
| `dim_city` | `city_name` | Unique canonical city name. |
| `dim_date` | `date_key` | ISO calendar date key. |
| `dim_date` | `analysis_week` | Custom Monday-based reporting week; may be negative for historical lookup dates. |
| `dim_date` | `iso_week` | ISO-8601 week number, distinct from `analysis_week`. |
| `dim_restaurant` | `restaurant_id` | Source restaurant identifier. |
| `dim_restaurant` | `name`, `cuisine` | Restaurant display name and cuisine category. |
| `dim_restaurant` | `city_id` | Foreign key to the restaurant's city. |
| `dim_restaurant` | `rating`, `avg_item_price` | Source rating and average item price (INR). |
| `dim_restaurant` | `onboarded_at` | Restaurant onboarding date. |
| `dim_campaign` | `campaign_id` | Source campaign identifier. |
| `dim_campaign` | `restaurant_id`, `city_id` | Campaign restaurant and its city; both reference dimensions. |
| `dim_campaign` | `start_date`, `end_date` | Inclusive campaign dates; both reference `dim_date`. |
| `dim_campaign` | `cpc_bid_inr`, `daily_budget_inr` | Cost-per-click bid and daily budget in INR. |
| `dim_campaign` | `objective` | Campaign objective from source. |
| `fact_orders` | `order_id` | Canonical order-attempt identifier and primary key. |
| `fact_orders` | `restaurant_id`, `city_id`, `date_key` | Restaurant, city, and order-date foreign keys. |
| `fact_orders` | `customer_id` | Source customer identifier; nullable and required to be non-null for attribution. |
| `fact_orders` | `order_ts` | Order timestamp. |
| `fact_orders` | `platform`, `app_version`, `payment_method` | Order channel, app version, and payment method. |
| `fact_orders` | `status` | `delivered`, `cancelled`, or `payment_failed`. |
| `fact_orders` | `items_value_inr`, `delivery_fee_inr`, `discount_inr` | Monetary components used to calculate net GMV, in INR. |
| `fact_orders` | `gmv_inr` | Net order value: items + delivery fee − discount, in INR. |
| `fact_ad_clicks` | `click_id` | Source click identifier and primary key. |
| `fact_ad_clicks` | `restaurant_id`, `campaign_id`, `city_id`, `date_key` | Restaurant, campaign, city, and click-date foreign keys. |
| `fact_ad_clicks` | `customer_id` | Customer associated with the click. |
| `fact_ad_clicks` | `click_ts` | Click timestamp. |
| `fact_ad_clicks` | `cost_inr` | Cost charged for the click, in INR. |
| `fact_ad_clicks` | `platform` | Click platform. |
| `fact_ad_clicks` | `valid_campaign_click` | Integer boolean: click date is within the campaign's inclusive dates. |
| `fact_ad_impressions` | `campaign_id`, `date_key` | Campaign and date; composite primary key. |
| `fact_ad_impressions` | `city_id` | City associated with the campaign. |
| `fact_ad_impressions` | `impressions`, `viewable_impressions` | Served and viewable impression counts. |
| `fact_ad_impressions` | `valid_campaign_day` | Integer boolean: date is within the campaign's inclusive dates. |
| `fact_attributed_orders` | `order_id` | Delivered order identifier; primary key enforces at most one attributed click per order. |
| `fact_attributed_orders` | `click_id` | Assigned valid click identifier. |
| `fact_sessions` | `city_id`, `date_key`, `platform`, `app_version` | Composite source grain and foreign keys for city/date. |
| `fact_sessions` | `sessions` | Session count. |
| `fact_calendar` | `city_id`, `date_key` | Composite city/date grain and foreign keys. |
| `fact_calendar` | `rain_mm` | Daily rainfall in millimetres. |
| `fact_calendar` | `is_festival` | Integer boolean indicating a festival. |
| `fact_calendar` | `festival_name` | Festival label; nullable when no festival name applies. |
| `fact_city_week` | `city_id`, `analysis_week` | Composite city/reporting-week grain and foreign keys. |
| `fact_city_week` | `delivered_orders`, `delivered_gmv_inr` | Delivered order count and net GMV in INR. |
| `fact_city_week` | `sessions` | Total sessions. |
| `fact_city_week` | `valid_clicks`, `valid_spend_inr` | Valid campaign clicks and their cost in INR. |
| `fact_city_week` | `impressions`, `viewable_impressions` | Served and viewable impressions on valid campaign days. |
| `fact_city_week` | `attributed_orders`, `attributed_gmv_inr` | Attributed delivered order count and net GMV in INR. |
| `fact_city_week` | `mean_rain_mm`, `festival_days` | Mean daily rainfall and festival-day count for the city-week. |

`fact_city_week` is expected to be a complete 9-city by 26-week panel (234
rows). `fact_orders.gmv_inr` is derived as `items_value_inr + delivery_fee_inr -
discount_inr`. Order attempts are retained, but delivered orders alone contribute
to delivered GMV, order-value comparisons, and attribution revenue.

Duplicate order IDs are resolved before loading to preserve the one-order grain:
identical duplicates are collapsed; where the only conflict is one missing and
one known customer ID, the known ID is retained. Other conflicts must be treated
as data errors rather than silently selected. Missing customer IDs cannot qualify
for click attribution.

## Metric definitions and ambiguity decisions

All monetary values are INR. Ratios are returned as fractions in query results
and displayed as percentages or multiples in reports.

| Metric | Definition used |
|---|---|
| GMV | Net order value: item value + delivery fee − discount. For performance reporting, include delivered orders only; exclude cancelled and payment-failed attempts. |
| Ad spend | Sum `cost_inr` for clicks with `valid_campaign_click = 1`, where click date is within the campaign's inclusive start/end dates. Pre-campaign clicks are excluded (368 clicks, INR 3,560.54 in the prepared data). |
| CTR | Distinct valid campaign clicks divided by served impressions on valid campaign days. Use all served impressions, not only viewable impressions, because the spec says impressions without narrowing the denominator. |
| Attributed order / conversion rate | A delivered order is attributed to the latest valid click for the same non-null customer and restaurant at or before order time, provided the order occurs within 7 days of that click (inclusive). Conversion rate is distinct attributed delivered orders divided by distinct valid clicks. |
| Attributed ROAS | Net GMV from those attributed delivered orders divided by valid click spend. This is the sales-style attribution result (3.75x in the prepared data), not a causal estimate. |
| Incremental ROAS | Difference-in-differences estimate of incremental delivered net GMV in the early-rollout city-period divided by valid click spend for that same treated period. It is an estimate with uncertainty, not attributed ROAS; the reproducible estimate is 0.50x with a 95% city-bootstrap interval of -0.07x to 1.09x. |
| Analysis week | Monday–Sunday, anchored at 6 April 2026 as week 1. It is distinct from ISO week. Only weeks 1–26 are the six-month analysis window. |

The difference-in-differences comparison uses the four cities launched first
from weeks 1–8 as pre-period and weeks 9–16 as post-period; the other five cities
serve as controls only until their launch in week 17. Do not interpret campaign
restaurant versus non-advertiser comparisons as causal: restaurants self-select
into advertising.

## Validation

Extract the seven supplied CSVs into `data\raw\`, then build the prepared
warehouse from the repository root:

```powershell
.\.venv\Scripts\python.exe -m src.analytics.build_warehouse
```

If `data\processed\boost.sqlite` already exists, use `--replace` to atomically
replace it after the new build passes its integrity checks. The builder rejects
conflicting duplicate orders, canonicalizes the documented city aliases, and
creates the dimensions, event facts, attribution table, and city-week mart from
the raw files.

Run the model and data checks:

```powershell
.\.venv\Scripts\python.exe -m pytest .\tests -q
```

Builder unit tests use a small generated source dataset. Schema and constraint
tests use an in-memory SQLite database. Data-integrity and mart-reconciliation
checks use `data\processed\boost.sqlite` in read-only mode; the database and raw
source files are intentionally excluded from Git. If testing a separate build,
set `BOOST_DATABASE_PATH` to its path before running pytest. When no prepared
database is present, only the data-backed checks are skipped, with a reason.
