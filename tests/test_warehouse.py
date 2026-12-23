import os
import sqlite3
from pathlib import Path

import pytest


ROOT_DIR = Path(__file__).resolve().parents[1]
DATABASE_PATH = Path(
    os.environ.get(
        "BOOST_DATABASE_PATH",
        str(ROOT_DIR / "data" / "processed" / "boost.sqlite"),
    )
).resolve()
SCHEMA_PATH = ROOT_DIR / "sql" / "schema.sql"

MODEL_GRAINS = {
    "dim_analysis_week": ("analysis_week",),
    "dim_city": ("city_id",),
    "dim_date": ("date_key",),
    "dim_restaurant": ("restaurant_id",),
    "dim_campaign": ("campaign_id",),
    "fact_orders": ("order_id",),
    "fact_ad_clicks": ("click_id",),
    "fact_ad_impressions": ("campaign_id", "date_key"),
    "fact_attributed_orders": ("order_id",),
    "fact_calendar": ("city_id", "date_key"),
    "fact_sessions": ("city_id", "date_key", "platform", "app_version"),
    "fact_city_week": ("city_id", "analysis_week"),
}


@pytest.fixture
def warehouse():
    if not DATABASE_PATH.exists():
        pytest.skip(
            "The prepared warehouse is not present; stage the dataset and "
            "data/processed/boost.sqlite to run integration checks."
        )

    connection = sqlite3.connect(
        DATABASE_PATH.as_uri() + "?mode=ro",
        uri=True,
    )
    connection.row_factory = sqlite3.Row
    try:
        yield connection
    finally:
        connection.close()


def _scalar(connection: sqlite3.Connection, query: str) -> int:
    return int(connection.execute(query).fetchone()[0])


def test_schema_ddl_creates_star_schema_and_constraints():
    connection = sqlite3.connect(":memory:")
    connection.execute("PRAGMA foreign_keys = ON")
    try:
        connection.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
        assert set(MODEL_GRAINS).issubset(tables)

        connection.execute(
            "INSERT INTO dim_city (city_id, city_name) VALUES (1, 'Pune')"
        )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO dim_city (city_id, city_name) VALUES (2, 'Pune')"
            )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO dim_city (city_id, city_name) VALUES (3, NULL)"
            )

        connection.execute(
            "INSERT INTO dim_analysis_week VALUES (1, '2026-04-06', '2026-04-12')"
        )
        city_week_insert = """
            INSERT INTO fact_city_week (
                city_id, analysis_week, delivered_orders, delivered_gmv_inr,
                sessions, valid_clicks, valid_spend_inr, impressions,
                viewable_impressions, attributed_orders, attributed_gmv_inr,
                mean_rain_mm, festival_days
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """
        valid_values = (1, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0)
        connection.execute(city_week_insert, valid_values)
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(city_week_insert, valid_values)
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(city_week_insert, (2, *valid_values[1:]))
    finally:
        connection.close()


def test_checked_in_schema_matches_prepared_warehouse(warehouse):
    schema_connection = sqlite3.connect(":memory:")
    schema_connection.row_factory = sqlite3.Row
    schema_connection.execute("PRAGMA foreign_keys = ON")
    try:
        schema_connection.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
        for table in MODEL_GRAINS:
            expected_columns = [
                (row["name"], row["type"], row["notnull"], row["pk"])
                for row in schema_connection.execute(f'PRAGMA table_info("{table}")')
            ]
            actual_columns = [
                (row["name"], row["type"], row["notnull"], row["pk"])
                for row in warehouse.execute(f'PRAGMA table_info("{table}")')
            ]
            assert actual_columns == expected_columns, (
                f"{table} differs from sql/schema.sql"
            )

            expected_foreign_keys = {
                (row["table"], row["from"], row["to"])
                for row in schema_connection.execute(
                    f'PRAGMA foreign_key_list("{table}")'
                )
            }
            actual_foreign_keys = {
                (row["table"], row["from"], row["to"])
                for row in warehouse.execute(f'PRAGMA foreign_key_list("{table}")')
            }
            assert actual_foreign_keys == expected_foreign_keys, (
                f"{table} foreign keys differ from sql/schema.sql"
            )

        def explicit_indexes(connection):
            names = [
                row["name"]
                for row in connection.execute(
                    """
                    SELECT name
                    FROM sqlite_master
                    WHERE type = 'index' AND sql IS NOT NULL
                    ORDER BY name
                    """
                )
            ]
            return {
                name: (
                    connection.execute(
                        "SELECT tbl_name FROM sqlite_master WHERE name = ?",
                        (name,),
                    ).fetchone()["tbl_name"],
                    tuple(
                        row["name"]
                        for row in connection.execute(
                            f'PRAGMA index_info("{name}")'
                        )
                    ),
                )
                for name in names
            }

        assert explicit_indexes(warehouse) == explicit_indexes(schema_connection)
    finally:
        schema_connection.close()


def test_warehouse_models_have_unique_non_null_grains_and_valid_relationships(
    warehouse,
):
    table_names = {
        row["name"]
        for row in warehouse.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        )
    }
    assert set(MODEL_GRAINS).issubset(table_names)

    for table, grain in MODEL_GRAINS.items():
        columns = {
            row["name"]
            for row in warehouse.execute(f'PRAGMA table_info("{table}")')
        }
        assert set(grain).issubset(columns), f"{table} is missing grain columns"

        grain_sql = ", ".join(f'"{column}"' for column in grain)
        duplicates = _scalar(
            warehouse,
            f"""
            SELECT COUNT(*)
            FROM (
                SELECT {grain_sql}
                FROM "{table}"
                GROUP BY {grain_sql}
                HAVING COUNT(*) > 1
            )
            """,
        )
        assert duplicates == 0, f"{table} has duplicate rows at grain {grain}"

        required_columns = [
            row["name"]
            for row in warehouse.execute(f'PRAGMA table_info("{table}")')
            if row["notnull"] or row["pk"]
        ]
        null_condition = " OR ".join(
            f'"{column}" IS NULL' for column in required_columns
        )
        nulls = _scalar(
            warehouse,
            f'SELECT COUNT(*) FROM "{table}" WHERE {null_condition}',
        )
        assert nulls == 0, f"{table} contains NULL in a required column"

    assert warehouse.execute("PRAGMA foreign_key_check").fetchall() == []


def test_dimension_links_and_business_value_constraints(warehouse):
    mismatch_checks = {
        "order restaurant/city": """
            SELECT COUNT(*)
            FROM fact_orders AS orders
            JOIN dim_restaurant AS restaurant USING (restaurant_id)
            WHERE orders.city_id != restaurant.city_id
        """,
        "click campaign/restaurant/city": """
            SELECT COUNT(*)
            FROM fact_ad_clicks AS clicks
            JOIN dim_campaign AS campaign USING (campaign_id)
            WHERE clicks.restaurant_id != campaign.restaurant_id
               OR clicks.city_id != campaign.city_id
        """,
        "impression campaign/city": """
            SELECT COUNT(*)
            FROM fact_ad_impressions AS impressions
            JOIN dim_campaign AS campaign USING (campaign_id)
            WHERE impressions.city_id != campaign.city_id
        """,
        "click validity flag": """
            SELECT COUNT(*)
            FROM fact_ad_clicks AS clicks
            JOIN dim_campaign AS campaign USING (campaign_id)
            WHERE clicks.valid_campaign_click NOT IN (0, 1)
               OR clicks.cost_inr < 0
               OR clicks.valid_campaign_click != (
                    date(clicks.click_ts)
                    BETWEEN campaign.start_date AND campaign.end_date
               )
        """,
        "campaign dates and budgets": """
            SELECT COUNT(*)
            FROM dim_campaign
            WHERE start_date > end_date
               OR cpc_bid_inr < 0
               OR daily_budget_inr < 0
        """,
        "analysis week boundaries": """
            SELECT COUNT(*)
            FROM dim_analysis_week
            WHERE julianday(week_end) - julianday(week_start) != 6
               OR strftime('%w', week_start) != '1'
               OR strftime('%w', week_end) != '0'
        """,
        "analysis date mapping": """
            SELECT COUNT(*)
            FROM dim_date AS date_dim
            JOIN dim_analysis_week AS analysis_week USING (analysis_week)
            WHERE date_dim.analysis_week BETWEEN 1 AND 26
              AND date_dim.date_key NOT BETWEEN
                  analysis_week.week_start AND analysis_week.week_end
        """,
        "order GMV arithmetic": """
            SELECT COUNT(*)
            FROM fact_orders
            WHERE ABS(
                gmv_inr - (items_value_inr + delivery_fee_inr - discount_inr)
            ) > 0.01
               OR items_value_inr < 0
               OR delivery_fee_inr < 0
               OR discount_inr < 0
               OR gmv_inr < 0
        """,
        "order status": """
            SELECT COUNT(*)
            FROM fact_orders
            WHERE status NOT IN ('delivered', 'cancelled', 'payment_failed')
        """,
        "impression counts": """
            SELECT COUNT(*)
            FROM fact_ad_impressions AS impressions
            JOIN dim_campaign AS campaign USING (campaign_id)
            WHERE impressions.impressions < 0
               OR impressions.viewable_impressions < 0
               OR impressions.viewable_impressions > impressions.impressions
               OR impressions.valid_campaign_day NOT IN (0, 1)
               OR impressions.valid_campaign_day != (
                    impressions.date_key
                    BETWEEN campaign.start_date AND campaign.end_date
               )
        """,
        "session, calendar, and weekly measures": """
            SELECT (
                SELECT COUNT(*) FROM fact_sessions WHERE sessions < 0
            ) + (
                SELECT COUNT(*)
                FROM fact_calendar
                WHERE rain_mm < 0 OR is_festival NOT IN (0, 1)
            ) + (
                SELECT COUNT(*)
                FROM fact_city_week
                WHERE delivered_orders < 0
                   OR delivered_gmv_inr < 0
                   OR sessions < 0
                   OR valid_clicks < 0
                   OR valid_spend_inr < 0
                   OR impressions < 0
                   OR viewable_impressions < 0
                   OR attributed_orders < 0
                   OR attributed_gmv_inr < 0
                   OR mean_rain_mm < 0
                   OR festival_days < 0
            )
        """,
    }

    for description, query in mismatch_checks.items():
        assert _scalar(warehouse, query) == 0, f"Invalid {description} rows found"


def test_attributed_orders_follow_last_click_window(warehouse):
    warehouse.execute(
        """
        CREATE TEMP TABLE attribution_clicks AS
        SELECT click_id, customer_id, restaurant_id, click_ts
        FROM fact_ad_clicks
        WHERE valid_campaign_click = 1
        """
    )
    warehouse.execute(
        """
        CREATE INDEX temp.idx_attribution_candidates
        ON attribution_clicks (customer_id, restaurant_id, click_ts)
        """
    )
    violations = _scalar(
        warehouse,
        """
        SELECT COUNT(*)
        FROM fact_attributed_orders AS attributed
        JOIN fact_orders AS orders USING (order_id)
        JOIN fact_ad_clicks AS click USING (click_id)
        WHERE orders.status != 'delivered'
           OR orders.customer_id IS NULL
           OR click.customer_id != orders.customer_id
           OR click.restaurant_id != orders.restaurant_id
           OR click.valid_campaign_click != 1
           OR julianday(orders.order_ts) < julianday(click.click_ts)
           OR julianday(orders.order_ts) > julianday(click.click_ts, '+7 days')
           OR EXISTS (
                SELECT 1
                FROM attribution_clicks AS later_click
                WHERE later_click.click_id != click.click_id
                  AND later_click.customer_id = orders.customer_id
                  AND later_click.restaurant_id = orders.restaurant_id
                  AND later_click.click_ts > click.click_ts
                  AND later_click.click_ts <= orders.order_ts
                  AND julianday(orders.order_ts)
                      <= julianday(later_click.click_ts, '+7 days')
           )
        """,
    )
    assert violations == 0


def test_city_week_panel_and_aggregates_reconcile(warehouse):
    panel = warehouse.execute(
        """
        SELECT COUNT(*) AS rows,
               COUNT(DISTINCT city_id) AS cities,
               COUNT(DISTINCT analysis_week) AS weeks
        FROM fact_city_week
        """
    ).fetchone()
    assert panel["rows"] == panel["cities"] * panel["weeks"]
    assert panel["cities"] == 9
    assert panel["weeks"] == 26

    mismatches = _scalar(
        warehouse,
        """
        WITH
        orders AS (
            SELECT orders.city_id, date_dim.analysis_week,
                   SUM(CASE WHEN orders.status = 'delivered' THEN 1 ELSE 0 END)
                       AS delivered_orders,
                   SUM(CASE WHEN orders.status = 'delivered'
                            THEN orders.gmv_inr ELSE 0 END) AS delivered_gmv_inr
            FROM fact_orders AS orders
            JOIN dim_date AS date_dim USING (date_key)
            GROUP BY orders.city_id, date_dim.analysis_week
        ),
        sessions AS (
            SELECT sessions.city_id, date_dim.analysis_week,
                   SUM(sessions.sessions) AS sessions
            FROM fact_sessions AS sessions
            JOIN dim_date AS date_dim USING (date_key)
            GROUP BY sessions.city_id, date_dim.analysis_week
        ),
        clicks AS (
            SELECT clicks.city_id, date_dim.analysis_week,
                   SUM(clicks.valid_campaign_click) AS valid_clicks,
                   SUM(CASE WHEN clicks.valid_campaign_click = 1
                            THEN clicks.cost_inr ELSE 0 END) AS valid_spend_inr
            FROM fact_ad_clicks AS clicks
            JOIN dim_date AS date_dim USING (date_key)
            GROUP BY clicks.city_id, date_dim.analysis_week
        ),
        impressions AS (
            SELECT impressions.city_id, date_dim.analysis_week,
                   SUM(CASE WHEN impressions.valid_campaign_day = 1
                            THEN impressions.impressions ELSE 0 END) AS impressions,
                   SUM(CASE WHEN impressions.valid_campaign_day = 1
                            THEN impressions.viewable_impressions ELSE 0 END)
                       AS viewable_impressions
            FROM fact_ad_impressions AS impressions
            JOIN dim_date AS date_dim USING (date_key)
            GROUP BY impressions.city_id, date_dim.analysis_week
        ),
        attributed AS (
            SELECT orders.city_id, date_dim.analysis_week,
                   COUNT(*) AS attributed_orders,
                   SUM(orders.gmv_inr) AS attributed_gmv_inr
            FROM fact_attributed_orders AS attributed
            JOIN fact_orders AS orders USING (order_id)
            JOIN dim_date AS date_dim USING (date_key)
            GROUP BY orders.city_id, date_dim.analysis_week
        ),
        calendar AS (
            SELECT calendar.city_id, date_dim.analysis_week,
                   AVG(calendar.rain_mm) AS mean_rain_mm,
                   SUM(calendar.is_festival) AS festival_days
            FROM fact_calendar AS calendar
            JOIN dim_date AS date_dim USING (date_key)
            GROUP BY calendar.city_id, date_dim.analysis_week
        )
        SELECT COUNT(*)
        FROM fact_city_week AS weekly
        LEFT JOIN orders USING (city_id, analysis_week)
        LEFT JOIN sessions USING (city_id, analysis_week)
        LEFT JOIN clicks USING (city_id, analysis_week)
        LEFT JOIN impressions USING (city_id, analysis_week)
        LEFT JOIN attributed USING (city_id, analysis_week)
        LEFT JOIN calendar USING (city_id, analysis_week)
        WHERE weekly.delivered_orders != COALESCE(orders.delivered_orders, 0)
           OR ABS(weekly.delivered_gmv_inr
                  - COALESCE(orders.delivered_gmv_inr, 0)) > 0.01
           OR weekly.sessions != COALESCE(sessions.sessions, 0)
           OR weekly.valid_clicks != COALESCE(clicks.valid_clicks, 0)
           OR ABS(weekly.valid_spend_inr
                  - COALESCE(clicks.valid_spend_inr, 0)) > 0.01
           OR weekly.impressions != COALESCE(impressions.impressions, 0)
           OR weekly.viewable_impressions
                  != COALESCE(impressions.viewable_impressions, 0)
           OR weekly.attributed_orders != COALESCE(attributed.attributed_orders, 0)
           OR ABS(weekly.attributed_gmv_inr
                  - COALESCE(attributed.attributed_gmv_inr, 0)) > 0.01
           OR ABS(weekly.mean_rain_mm - COALESCE(calendar.mean_rain_mm, 0)) > 0.01
           OR weekly.festival_days != COALESCE(calendar.festival_days, 0)
        """,
    )
    assert mismatches == 0
