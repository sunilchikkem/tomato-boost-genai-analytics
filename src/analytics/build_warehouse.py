import argparse
import csv
import json
import math
import os
import sqlite3
import tempfile
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any


ROOT_DIR = Path(__file__).resolve().parents[2]
SCHEMA_PATH = ROOT_DIR / "sql" / "schema.sql"
DEFAULT_RAW_DIR = ROOT_DIR / "data" / "raw"
DEFAULT_OUTPUT_PATH = ROOT_DIR / "data" / "processed" / "boost.sqlite"
ANALYSIS_START = date(2026, 4, 6)
ANALYSIS_END = date(2026, 10, 4)

CSV_COLUMNS = {
    "orders.csv": (
        "order_id",
        "restaurant_id",
        "customer_id",
        "city",
        "order_ts",
        "platform",
        "app_version",
        "payment_method",
        "items_value_inr",
        "delivery_fee_inr",
        "discount_inr",
        "status",
    ),
    "ad_clicks.csv": (
        "click_id",
        "restaurant_id",
        "customer_id",
        "click_ts",
        "campaign_id",
        "cost_inr",
        "platform",
    ),
    "ad_impressions.csv": (
        "campaign_id",
        "date",
        "impressions",
        "viewable_impressions",
    ),
    "campaigns.csv": (
        "campaign_id",
        "restaurant_id",
        "start_date",
        "end_date",
        "cpc_bid_inr",
        "daily_budget_inr",
        "objective",
    ),
    "restaurants.csv": (
        "restaurant_id",
        "name",
        "city",
        "cuisine",
        "rating",
        "avg_item_price",
        "onboarded_at",
    ),
    "sessions.csv": ("city", "date", "platform", "app_version", "sessions"),
    "calendar.csv": ("date", "city", "rain_mm", "is_festival", "festival_name"),
}
NULLABLE_COLUMNS = {
    "orders.csv": {"customer_id"},
    "calendar.csv": {"festival_name"},
}
NUMERIC_COLUMNS = {
    "orders.csv": {
        "items_value_inr",
        "delivery_fee_inr",
        "discount_inr",
    },
    "ad_clicks.csv": {"cost_inr"},
    "ad_impressions.csv": {"impressions", "viewable_impressions"},
    "campaigns.csv": {"cpc_bid_inr", "daily_budget_inr"},
    "restaurants.csv": {"rating", "avg_item_price"},
    "sessions.csv": {"sessions"},
    "calendar.csv": {"rain_mm"},
}
INTEGER_COLUMNS = {
    "ad_impressions.csv": {"impressions", "viewable_impressions"},
    "sessions.csv": {"sessions"},
}
TIMESTAMP_COLUMNS = {
    "orders.csv": {"order_ts"},
    "ad_clicks.csv": {"click_ts"},
}
DATE_COLUMNS = {
    "ad_impressions.csv": {"date"},
    "campaigns.csv": {"start_date", "end_date"},
    "restaurants.csv": {"onboarded_at"},
    "sessions.csv": {"date"},
    "calendar.csv": {"date"},
}
CITY_ALIASES = {
    "Bangalore": "Bengaluru",
    "Bombay": "Mumbai",
    "Calcutta": "Kolkata",
    "New Delhi": "Delhi",
}


def _normalize_city(value: str) -> str:
    return CITY_ALIASES.get(value, value)


def _validate_date(value: str, filename: str, column: str) -> None:
    try:
        if column in TIMESTAMP_COLUMNS.get(filename, set()):
            datetime.fromisoformat(value.replace("Z", "+00:00"))
        else:
            date.fromisoformat(value)
    except ValueError as error:
        raise ValueError(
            f"Invalid {column} value in {filename}: {value!r}"
        ) from error


def _validate_numeric(value: str, filename: str, column: str) -> None:
    try:
        number = float(value)
    except ValueError as error:
        raise ValueError(
            f"Invalid numeric {column} value in {filename}: {value!r}"
        ) from error
    if not math.isfinite(number):
        raise ValueError(
            f"Non-finite {column} value in {filename}: {value!r}"
        )
    if column in INTEGER_COLUMNS.get(filename, set()) and not number.is_integer():
        raise ValueError(
            f"Expected an integer {column} value in {filename}: {value!r}"
        )


def _load_csv(
    connection: sqlite3.Connection,
    raw_dir: Path,
    filename: str,
    columns: tuple[str, ...],
    source_dates: set[date],
) -> int:
    path = raw_dir / filename
    if not path.is_file():
        raise FileNotFoundError(f"Required source CSV is missing: {path}")

    table = f"stg_{path.stem}"
    column_sql = ", ".join(f'"{column}" TEXT' for column in columns)
    connection.execute(f'CREATE TEMP TABLE "{table}" ({column_sql})')
    placeholders = ", ".join("?" for _ in columns)
    insert_sql = f'INSERT INTO "{table}" VALUES ({placeholders})'
    nullable = NULLABLE_COLUMNS.get(filename, set())
    numeric = NUMERIC_COLUMNS.get(filename, set())
    dates = DATE_COLUMNS.get(filename, set()) | TIMESTAMP_COLUMNS.get(filename, set())
    batch: list[tuple[str | None, ...]] = []
    row_count = 0

    with path.open(encoding="utf-8-sig", newline="") as source_file:
        reader = csv.DictReader(source_file)
        if tuple(reader.fieldnames or ()) != columns:
            raise ValueError(
                f"Unexpected columns in {path.name}: {reader.fieldnames!r}"
            )

        for line_number, row in enumerate(reader, start=2):
            if None in row:
                raise ValueError(f"Unexpected extra field in {path} line {line_number}")

            values: list[str | None] = []
            for column in columns:
                value = row[column]
                value = value.strip() if value is not None else None
                if value == "":
                    value = None

                if value is None and column not in nullable:
                    raise ValueError(
                        f"Unexpected empty {column} in {path} line {line_number}"
                    )
                if value is not None:
                    if column == "city":
                        value = _normalize_city(value)
                    if column in numeric:
                        _validate_numeric(value, filename, column)
                    if column in dates:
                        _validate_date(value, filename, column)
                        date_value = (
                            value[:10]
                            if column in TIMESTAMP_COLUMNS.get(filename, set())
                            else value
                        )
                        source_dates.add(date.fromisoformat(date_value))
                    if filename == "calendar.csv" and column == "is_festival":
                        normalized = value.casefold()
                        if normalized not in {"true", "false", "1", "0"}:
                            raise ValueError(
                                f"Invalid is_festival value in {path} line "
                                f"{line_number}: {value!r}"
                            )
                        value = "1" if normalized in {"true", "1"} else "0"

                values.append(value)

            batch.append(tuple(values))
            row_count += 1
            if len(batch) == 10_000:
                connection.executemany(insert_sql, batch)
                batch.clear()

        if batch:
            connection.executemany(insert_sql, batch)

    if row_count == 0:
        raise ValueError(f"Source CSV is empty: {path}")
    return row_count


def _validate_duplicate_orders(connection: sqlite3.Connection) -> int:
    connection.execute(
        "CREATE INDEX temp.idx_stg_orders_order_id ON stg_orders (order_id)"
    )
    duplicate_rows = connection.execute(
        """
        SELECT orders.*
        FROM stg_orders AS orders
        JOIN (
            SELECT order_id
            FROM stg_orders
            GROUP BY order_id
            HAVING COUNT(*) > 1
        ) AS duplicates USING (order_id)
        ORDER BY orders.order_id, orders.rowid
        """
    )
    signatures: dict[str, tuple[Any, ...]] = {}
    customers: dict[str, set[str]] = defaultdict(set)
    repeated_rows = 0

    for row in duplicate_rows:
        order_id = row["order_id"]
        signature = tuple(
            row[column]
            for column in CSV_COLUMNS["orders.csv"]
            if column != "customer_id"
        )
        if order_id in signatures and signatures[order_id] != signature:
            raise ValueError(
                f"Conflicting duplicate order {order_id}: fields other than "
                "customer_id differ after city-alias normalization."
            )
        signatures[order_id] = signature
        if row["customer_id"] is not None:
            customers[order_id].add(row["customer_id"])
        repeated_rows += 1

    conflicting_customers = [
        order_id for order_id, values in customers.items() if len(values) > 1
    ]
    if conflicting_customers:
        raise ValueError(
            "Conflicting customer IDs for duplicate orders: "
            + ", ".join(conflicting_customers[:10])
        )

    return repeated_rows - len(signatures)


def _create_dimensions(
    connection: sqlite3.Connection,
    source_dates: set[date],
) -> None:
    cities = [
        row[0]
        for row in connection.execute(
            "SELECT DISTINCT city FROM stg_restaurants ORDER BY city"
        )
    ]
    if not cities:
        raise ValueError("No restaurant cities were found.")

    source_cities = {
        row[0]
        for table in ("stg_orders", "stg_sessions", "stg_calendar")
        for row in connection.execute(f'SELECT DISTINCT city FROM "{table}"')
    }
    unknown_cities = source_cities - set(cities)
    if unknown_cities:
        raise ValueError(
            "City names have no matching restaurant dimension: "
            + ", ".join(sorted(unknown_cities))
        )

    connection.executemany(
        "INSERT INTO dim_city (city_id, city_name) VALUES (?, ?)",
        [(city_id, city) for city_id, city in enumerate(cities, start=1)],
    )

    week_span = (ANALYSIS_END - ANALYSIS_START).days + 1
    if week_span % 7:
        raise ValueError("Analysis dates must cover complete Monday-Sunday weeks.")
    week_count = week_span // 7
    connection.executemany(
        """
        INSERT INTO dim_analysis_week (analysis_week, week_start, week_end)
        VALUES (?, ?, ?)
        """,
        [
            (
                week_number,
                (ANALYSIS_START + timedelta(days=7 * (week_number - 1))).isoformat(),
                (ANALYSIS_START + timedelta(days=7 * week_number - 1)).isoformat(),
            )
            for week_number in range(1, week_count + 1)
        ],
    )

    if not source_dates:
        raise ValueError("No dates were found in the source CSVs.")
    first_date = min(source_dates)
    last_date = max(source_dates)
    dates = [
        first_date + timedelta(days=offset)
        for offset in range((last_date - first_date).days + 1)
    ]
    connection.executemany(
        """
        INSERT INTO dim_date (date_key, analysis_week, iso_week)
        VALUES (?, ?, ?)
        """,
        [
            (
                day.isoformat(),
                (day - ANALYSIS_START).days // 7 + 1,
                day.isocalendar().week,
            )
            for day in dates
        ],
    )

    connection.execute(
        """
        INSERT INTO dim_restaurant (
            restaurant_id, name, city_id, cuisine, rating, avg_item_price,
            onboarded_at
        )
        SELECT restaurant.restaurant_id, restaurant.name, city.city_id,
               restaurant.cuisine, CAST(restaurant.rating AS REAL),
               CAST(restaurant.avg_item_price AS REAL), restaurant.onboarded_at
        FROM stg_restaurants AS restaurant
        JOIN dim_city AS city ON city.city_name = restaurant.city
        """
    )
    connection.execute(
        """
        INSERT INTO dim_campaign (
            campaign_id, restaurant_id, city_id, start_date, end_date,
            cpc_bid_inr, daily_budget_inr, objective
        )
        SELECT campaign.campaign_id, restaurant.restaurant_id,
               restaurant.city_id, campaign.start_date, campaign.end_date,
               CAST(campaign.cpc_bid_inr AS REAL),
               CAST(campaign.daily_budget_inr AS REAL), campaign.objective
        FROM stg_campaigns AS campaign
        JOIN dim_restaurant AS restaurant USING (restaurant_id)
        """
    )


def _create_event_facts(
    connection: sqlite3.Connection,
    index_statements: list[str],
) -> None:
    connection.execute(
        """
        INSERT INTO fact_orders (
            order_id, restaurant_id, city_id, date_key, customer_id, order_ts,
            platform, app_version, payment_method, status, items_value_inr,
            delivery_fee_inr, discount_inr, gmv_inr
        )
        WITH ranked_orders AS (
            SELECT source.*,
                   ROW_NUMBER() OVER (
                       PARTITION BY order_id
                       ORDER BY (customer_id IS NOT NULL) DESC, rowid
                   ) AS duplicate_rank
            FROM stg_orders AS source
        )
        SELECT orders.order_id, orders.restaurant_id, city.city_id,
               substr(orders.order_ts, 1, 10), orders.customer_id,
               orders.order_ts, orders.platform, orders.app_version,
               orders.payment_method, orders.status,
               CAST(orders.items_value_inr AS REAL),
               CAST(orders.delivery_fee_inr AS REAL),
               CAST(orders.discount_inr AS REAL),
               CAST(orders.items_value_inr AS REAL)
                   + CAST(orders.delivery_fee_inr AS REAL)
                   - CAST(orders.discount_inr AS REAL)
        FROM ranked_orders AS orders
        JOIN dim_city AS city ON city.city_name = orders.city
        WHERE orders.duplicate_rank = 1
        """
    )
    connection.execute(
        """
        INSERT INTO fact_ad_clicks (
            click_id, restaurant_id, campaign_id, city_id, date_key, customer_id,
            click_ts, cost_inr, platform, valid_campaign_click
        )
        SELECT click.click_id, click.restaurant_id, campaign.campaign_id,
               campaign.city_id, substr(click.click_ts, 1, 10),
               click.customer_id, click.click_ts, CAST(click.cost_inr AS REAL),
               click.platform,
               CASE WHEN date(click.click_ts)
                         BETWEEN campaign.start_date AND campaign.end_date
                    THEN 1 ELSE 0 END
        FROM stg_ad_clicks AS click
        JOIN dim_campaign AS campaign USING (campaign_id)
        """
    )
    connection.execute(
        """
        INSERT INTO fact_ad_impressions (
            campaign_id, city_id, date_key, impressions, viewable_impressions,
            valid_campaign_day
        )
        SELECT source.campaign_id, campaign.city_id, source.date,
               CAST(source.impressions AS INTEGER),
               CAST(source.viewable_impressions AS INTEGER),
               CASE WHEN source.date BETWEEN campaign.start_date AND campaign.end_date
                    THEN 1 ELSE 0 END
        FROM stg_ad_impressions AS source
        JOIN dim_campaign AS campaign USING (campaign_id)
        """
    )
    connection.execute(
        """
        INSERT INTO fact_sessions (
            city_id, date_key, platform, app_version, sessions
        )
        SELECT city.city_id, source.date, source.platform, source.app_version,
               CAST(source.sessions AS INTEGER)
        FROM stg_sessions AS source
        JOIN dim_city AS city ON city.city_name = source.city
        """
    )
    connection.execute(
        """
        INSERT INTO fact_calendar (
            city_id, date_key, rain_mm, is_festival, festival_name
        )
        SELECT city.city_id, source.date, CAST(source.rain_mm AS REAL),
               CAST(source.is_festival AS INTEGER), source.festival_name
        FROM stg_calendar AS source
        JOIN dim_city AS city ON city.city_name = source.city
        """
    )
    for statement in index_statements:
        connection.execute(statement)
    _create_attribution(connection)
    _create_city_week_mart(connection)
    connection.execute("PRAGMA optimize")


def _create_attribution(connection: sqlite3.Connection) -> None:
    connection.execute(
        """
        INSERT INTO fact_attributed_orders (order_id, click_id)
        WITH eligible_clicks AS (
            SELECT orders.order_id, clicks.click_id,
                   ROW_NUMBER() OVER (
                       PARTITION BY orders.order_id
                       ORDER BY clicks.click_ts DESC, clicks.click_id DESC
                   ) AS click_rank
            FROM fact_orders AS orders
            JOIN fact_ad_clicks AS clicks
              INDEXED BY idx_clicks_customer_restaurant
              ON clicks.customer_id = orders.customer_id
             AND clicks.restaurant_id = orders.restaurant_id
            WHERE orders.status = 'delivered'
              AND orders.customer_id IS NOT NULL
              AND clicks.valid_campaign_click = 1
              AND julianday(orders.order_ts) >= julianday(clicks.click_ts)
              AND julianday(orders.order_ts)
                    <= julianday(clicks.click_ts, '+7 days')
        )
        SELECT order_id, click_id
        FROM eligible_clicks
        WHERE click_rank = 1
        """
    )


def _create_city_week_mart(connection: sqlite3.Connection) -> None:
    connection.execute(
        """
        INSERT INTO fact_city_week (
            city_id, analysis_week, delivered_orders, delivered_gmv_inr,
            sessions, valid_clicks, valid_spend_inr, impressions,
            viewable_impressions, attributed_orders, attributed_gmv_inr,
            mean_rain_mm, festival_days
        )
        WITH
        order_week AS (
            SELECT orders.city_id, date_dim.analysis_week,
                   COUNT(*) AS delivered_orders,
                   SUM(orders.gmv_inr) AS delivered_gmv_inr
            FROM fact_orders AS orders
            JOIN dim_date AS date_dim USING (date_key)
            WHERE orders.status = 'delivered'
            GROUP BY orders.city_id, date_dim.analysis_week
        ),
        session_week AS (
            SELECT sessions.city_id, date_dim.analysis_week,
                   SUM(sessions.sessions) AS sessions
            FROM fact_sessions AS sessions
            JOIN dim_date AS date_dim USING (date_key)
            GROUP BY sessions.city_id, date_dim.analysis_week
        ),
        click_week AS (
            SELECT clicks.city_id, date_dim.analysis_week,
                   COUNT(*) AS valid_clicks,
                   SUM(clicks.cost_inr) AS valid_spend_inr
            FROM fact_ad_clicks AS clicks
            JOIN dim_date AS date_dim USING (date_key)
            WHERE clicks.valid_campaign_click = 1
            GROUP BY clicks.city_id, date_dim.analysis_week
        ),
        impression_week AS (
            SELECT impressions.city_id, date_dim.analysis_week,
                   SUM(impressions.impressions) AS impressions,
                   SUM(impressions.viewable_impressions) AS viewable_impressions
            FROM fact_ad_impressions AS impressions
            JOIN dim_date AS date_dim USING (date_key)
            WHERE impressions.valid_campaign_day = 1
            GROUP BY impressions.city_id, date_dim.analysis_week
        ),
        attributed_week AS (
            SELECT orders.city_id, date_dim.analysis_week,
                   COUNT(*) AS attributed_orders,
                   SUM(orders.gmv_inr) AS attributed_gmv_inr
            FROM fact_attributed_orders AS attributed
            JOIN fact_orders AS orders USING (order_id)
            JOIN dim_date AS date_dim USING (date_key)
            GROUP BY orders.city_id, date_dim.analysis_week
        ),
        calendar_week AS (
            SELECT calendar.city_id, date_dim.analysis_week,
                   AVG(calendar.rain_mm) AS mean_rain_mm,
                   SUM(calendar.is_festival) AS festival_days
            FROM fact_calendar AS calendar
            JOIN dim_date AS date_dim USING (date_key)
            GROUP BY calendar.city_id, date_dim.analysis_week
        )
        SELECT city.city_id, week.analysis_week,
               COALESCE(orders.delivered_orders, 0),
               COALESCE(orders.delivered_gmv_inr, 0),
               COALESCE(sessions.sessions, 0),
               COALESCE(clicks.valid_clicks, 0),
               COALESCE(clicks.valid_spend_inr, 0),
               COALESCE(impressions.impressions, 0),
               COALESCE(impressions.viewable_impressions, 0),
               COALESCE(attributed.attributed_orders, 0),
               COALESCE(attributed.attributed_gmv_inr, 0),
               COALESCE(calendar.mean_rain_mm, 0),
               COALESCE(calendar.festival_days, 0)
        FROM dim_city AS city
        CROSS JOIN dim_analysis_week AS week
        LEFT JOIN order_week AS orders
          ON orders.city_id = city.city_id
         AND orders.analysis_week = week.analysis_week
        LEFT JOIN session_week AS sessions
          ON sessions.city_id = city.city_id
         AND sessions.analysis_week = week.analysis_week
        LEFT JOIN click_week AS clicks
          ON clicks.city_id = city.city_id
         AND clicks.analysis_week = week.analysis_week
        LEFT JOIN impression_week AS impressions
          ON impressions.city_id = city.city_id
         AND impressions.analysis_week = week.analysis_week
        LEFT JOIN attributed_week AS attributed
          ON attributed.city_id = city.city_id
         AND attributed.analysis_week = week.analysis_week
        LEFT JOIN calendar_week AS calendar
          ON calendar.city_id = city.city_id
         AND calendar.analysis_week = week.analysis_week
        """
    )


def _validate_warehouse(connection: sqlite3.Connection) -> dict[str, int]:
    integrity = connection.execute("PRAGMA integrity_check").fetchone()[0]
    if integrity != "ok":
        raise ValueError(f"SQLite integrity check failed: {integrity}")

    foreign_key_errors = connection.execute("PRAGMA foreign_key_check").fetchall()
    if foreign_key_errors:
        raise ValueError(
            f"Warehouse contains {len(foreign_key_errors)} foreign-key violations."
        )

    city_count = connection.execute("SELECT COUNT(*) FROM dim_city").fetchone()[0]
    week_count = connection.execute(
        "SELECT COUNT(*) FROM dim_analysis_week"
    ).fetchone()[0]
    city_week_count = connection.execute(
        "SELECT COUNT(*) FROM fact_city_week"
    ).fetchone()[0]
    if city_week_count != city_count * week_count:
        raise ValueError(
            "City-week mart is incomplete: "
            f"{city_week_count} rows for {city_count} cities and {week_count} weeks."
        )

    return {
        table: connection.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]
        for table in (
            "dim_city",
            "dim_analysis_week",
            "dim_date",
            "dim_restaurant",
            "dim_campaign",
            "fact_orders",
            "fact_ad_clicks",
            "fact_ad_impressions",
            "fact_attributed_orders",
            "fact_sessions",
            "fact_calendar",
            "fact_city_week",
        )
    }


def build_warehouse(
    raw_dir: Path = DEFAULT_RAW_DIR,
    output_path: Path = DEFAULT_OUTPUT_PATH,
    replace_existing: bool = False,
) -> dict[str, Any]:
    raw_dir = raw_dir.resolve()
    output_path = output_path.resolve()
    if output_path.exists() and not replace_existing:
        raise FileExistsError(
            f"Warehouse already exists: {output_path}. "
            "Pass --replace to atomically replace it after a successful build."
        )
    if not SCHEMA_PATH.is_file():
        raise FileNotFoundError(f"Warehouse schema is missing: {SCHEMA_PATH}")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    temp_descriptor, temp_name = tempfile.mkstemp(
        prefix=f".{output_path.stem}.",
        suffix=".sqlite.tmp",
        dir=output_path.parent,
    )
    os.close(temp_descriptor)
    temp_path = Path(temp_name)
    source_counts: dict[str, int] = {}
    source_dates: set[date] = set()
    connection: sqlite3.Connection | None = None

    try:
        connection = sqlite3.connect(temp_path)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA synchronous = NORMAL")
        connection.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
        index_statements = [
            row["sql"]
            for row in connection.execute(
                """
                SELECT sql
                FROM sqlite_master
                WHERE type = 'index' AND sql IS NOT NULL
                ORDER BY name
                """
            )
        ]
        index_names = [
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
        for index_name in index_names:
            connection.execute(f'DROP INDEX "{index_name}"')

        for filename, columns in CSV_COLUMNS.items():
            source_counts[filename] = _load_csv(
                connection, raw_dir, filename, columns, source_dates
            )
            print(
                f"Loaded {filename}: {source_counts[filename]:,} rows",
                flush=True,
            )

        print("Checking duplicate order IDs...", flush=True)
        duplicate_rows_removed = _validate_duplicate_orders(connection)
        print(
            f"Canonicalized duplicate orders: "
            f"{duplicate_rows_removed:,} duplicate rows removed",
            flush=True,
        )
        print("Building dimensions and fact tables...", flush=True)
        _create_dimensions(connection, source_dates)
        print("Dimensions built.", flush=True)
        _create_event_facts(connection, index_statements)
        print("Checking warehouse integrity...", flush=True)
        model_counts = _validate_warehouse(connection)
        connection.commit()
        connection.close()
        connection = None

        if output_path.exists() and not replace_existing:
            raise FileExistsError(
                f"Warehouse appeared while building: {output_path}. "
                "No existing file was replaced."
            )
        os.replace(temp_path, output_path)
        return {
            "database": str(output_path),
            "source_rows": source_counts,
            "duplicate_order_rows_removed": duplicate_rows_removed,
            "model_rows": model_counts,
        }
    finally:
        if connection is not None:
            connection.close()
        if temp_path.exists():
            temp_path.unlink()


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Build the Tomato Boost SQLite warehouse from raw CSV files."
    )
    parser.add_argument(
        "--raw-dir",
        type=Path,
        default=DEFAULT_RAW_DIR,
        help="Directory containing the seven source CSV files.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_OUTPUT_PATH,
        help="Destination SQLite file (default: data/processed/boost.sqlite).",
    )
    parser.add_argument(
        "--replace",
        action="store_true",
        help="Atomically replace an existing destination after a successful build.",
    )
    return parser.parse_args()


def main() -> None:
    args = _parse_args()
    summary = build_warehouse(
        raw_dir=args.raw_dir,
        output_path=args.output,
        replace_existing=args.replace,
    )
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
