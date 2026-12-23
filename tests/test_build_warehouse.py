import csv
import sqlite3
from pathlib import Path

import pytest

from src.analytics.build_warehouse import build_warehouse


SOURCE_ROWS = {
    "orders.csv": (
        (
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
        [
            (
                "O1",
                "RBEN001",
                "",
                "Bangalore",
                "2026-04-07T10:00:00",
                "android",
                "7.3.2",
                "upi",
                "100",
                "10",
                "0",
                "delivered",
            ),
            (
                "O1",
                "RBEN001",
                "U1",
                "Bengaluru",
                "2026-04-07T10:00:00",
                "android",
                "7.3.2",
                "upi",
                "100",
                "10",
                "0",
                "delivered",
            ),
        ],
    ),
    "ad_clicks.csv": (
        (
            "click_id",
            "restaurant_id",
            "customer_id",
            "click_ts",
            "campaign_id",
            "cost_inr",
            "platform",
        ),
        [
            (
                "K1",
                "RBEN001",
                "U1",
                "2026-04-07T09:00:00",
                "CMP1",
                "5",
                "android",
            )
        ],
    ),
    "ad_impressions.csv": (
        ("campaign_id", "date", "impressions", "viewable_impressions"),
        [("CMP1", "2026-04-07", "100", "80")],
    ),
    "campaigns.csv": (
        (
            "campaign_id",
            "restaurant_id",
            "start_date",
            "end_date",
            "cpc_bid_inr",
            "daily_budget_inr",
            "objective",
        ),
        [("CMP1", "RBEN001", "2026-04-06", "2026-04-12", "5", "100", "orders")],
    ),
    "restaurants.csv": (
        (
            "restaurant_id",
            "name",
            "city",
            "cuisine",
            "rating",
            "avg_item_price",
            "onboarded_at",
        ),
        [("RBEN001", "Test Kitchen", "Bengaluru", "Pizza", "4.5", "300", "2024-01-01")],
    ),
    "sessions.csv": (
        ("city", "date", "platform", "app_version", "sessions"),
        [("Bangalore", "2026-04-07", "android", "7.3.2", "100")],
    ),
    "calendar.csv": (
        ("date", "city", "rain_mm", "is_festival", "festival_name"),
        [("2026-04-07", "Bengaluru", "0", "False", "")],
    ),
}


def _write_source_files(raw_dir: Path, orders=None) -> None:
    raw_dir.mkdir(parents=True)
    for filename, (columns, rows) in SOURCE_ROWS.items():
        if filename == "orders.csv" and orders is not None:
            rows = orders
        with (raw_dir / filename).open("w", encoding="utf-8", newline="") as source:
            writer = csv.writer(source)
            writer.writerow(columns)
            writer.writerows(rows)


def test_builds_star_schema_from_source_csvs(tmp_path):
    raw_dir = tmp_path / "raw"
    output_path = tmp_path / "warehouse.sqlite"
    _write_source_files(raw_dir)

    summary = build_warehouse(raw_dir=raw_dir, output_path=output_path)

    assert summary["source_rows"]["orders.csv"] == 2
    assert summary["duplicate_order_rows_removed"] == 1
    assert summary["model_rows"]["fact_orders"] == 1
    assert summary["model_rows"]["fact_attributed_orders"] == 1
    assert summary["model_rows"]["fact_city_week"] == 26

    database_uri = output_path.as_uri() + "?mode=ro"
    with sqlite3.connect(database_uri, uri=True) as connection:
        connection.row_factory = sqlite3.Row
        order = connection.execute(
            "SELECT customer_id, gmv_inr FROM fact_orders"
        ).fetchone()
        assert order["customer_id"] == "U1"
        assert order["gmv_inr"] == pytest.approx(110)

        assert connection.execute(
            "SELECT COUNT(*) FROM fact_attributed_orders"
        ).fetchone()[0] == 1
        assert connection.execute(
            """
            SELECT COUNT(*) = CAST(
                julianday(MAX(date_key)) - julianday(MIN(date_key)) + 1
                AS INTEGER
            )
            FROM dim_date
            """
        ).fetchone()[0] == 1
        weekly = connection.execute(
            "SELECT * FROM fact_city_week WHERE analysis_week = 1"
        ).fetchone()
        assert weekly["delivered_orders"] == 1
        assert weekly["delivered_gmv_inr"] == pytest.approx(110)
        assert weekly["sessions"] == 100
        assert weekly["valid_clicks"] == 1
        assert weekly["valid_spend_inr"] == pytest.approx(5)
        assert weekly["impressions"] == 100
        assert weekly["viewable_impressions"] == 80
        assert weekly["attributed_orders"] == 1
        assert weekly["attributed_gmv_inr"] == pytest.approx(110)


def test_build_fails_on_conflicting_duplicate_order(tmp_path):
    raw_dir = tmp_path / "raw"
    output_path = tmp_path / "warehouse.sqlite"
    first_order = list(SOURCE_ROWS["orders.csv"][1][0])
    conflicting_order = list(first_order)
    conflicting_order[2] = "U1"
    conflicting_order[8] = "101"
    _write_source_files(raw_dir, orders=[first_order, conflicting_order])

    with pytest.raises(ValueError, match="Conflicting duplicate order"):
        build_warehouse(raw_dir=raw_dir, output_path=output_path)

    assert not output_path.exists()
