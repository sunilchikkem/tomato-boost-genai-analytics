import argparse
import json
import math
import sqlite3
from collections import defaultdict
from pathlib import Path
from typing import Mapping, Sequence


ROOT_DIR = Path(__file__).resolve().parents[2]
DEFAULT_DATABASE_PATH = ROOT_DIR / "data" / "processed" / "boost.sqlite"
DEFAULT_OUTPUT_PATH = ROOT_DIR / "outputs" / "week21_root_cause.json"
BASELINE_WEEK = 20
INCIDENT_WEEK = 21
CITY_NAME = "Kolkata"
LOW_CONVERSION_VERSION = "7.4.0"
COMPARISON_VERSION = "7.4.1"
PREVIOUS_VERSION = "7.3.5"

CITY_WEEK_SQL = """
SELECT city.city_name, weekly.analysis_week, weekly.delivered_orders,
       weekly.delivered_gmv_inr, weekly.sessions, weekly.mean_rain_mm
FROM fact_city_week AS weekly
JOIN dim_city AS city USING (city_id)
WHERE weekly.analysis_week IN (20, 21)
ORDER BY city.city_name, weekly.analysis_week
"""
APP_SESSIONS_SQL = """
SELECT city.city_name, date_dim.analysis_week, sessions.platform,
       sessions.app_version, SUM(sessions.sessions) AS sessions
FROM fact_sessions AS sessions
JOIN dim_city AS city USING (city_id)
JOIN dim_date AS date_dim USING (date_key)
WHERE city.city_name = 'Kolkata'
  AND date_dim.analysis_week IN (20, 21)
GROUP BY city.city_name, date_dim.analysis_week, sessions.platform,
         sessions.app_version
ORDER BY date_dim.analysis_week, sessions.platform, sessions.app_version
"""
APP_ORDERS_SQL = """
SELECT city.city_name, date_dim.analysis_week, orders.platform,
       orders.app_version, COUNT(*) AS delivered_orders,
       SUM(orders.gmv_inr) AS gmv_inr
FROM fact_orders AS orders
JOIN dim_city AS city USING (city_id)
JOIN dim_date AS date_dim USING (date_key)
WHERE city.city_name = 'Kolkata'
  AND date_dim.analysis_week IN (20, 21)
  AND orders.status = 'delivered'
GROUP BY city.city_name, date_dim.analysis_week, orders.platform,
         orders.app_version
ORDER BY date_dim.analysis_week, orders.platform, orders.app_version
"""


def decompose_gmv(
    baseline_sessions: float,
    baseline_orders: float,
    baseline_gmv: float,
    incident_sessions: float,
    incident_orders: float,
    incident_gmv: float,
) -> dict[str, float]:
    if min(baseline_sessions, baseline_orders, incident_sessions, incident_orders) <= 0:
        raise ValueError("Both weeks must have positive sessions and delivered orders.")

    baseline_conversion = baseline_orders / baseline_sessions
    incident_conversion = incident_orders / incident_sessions
    baseline_aov = baseline_gmv / baseline_orders
    incident_aov = incident_gmv / incident_orders

    traffic_effect = (
        (incident_sessions - baseline_sessions)
        * baseline_conversion
        * baseline_aov
    )
    conversion_effect = (
        incident_sessions
        * (incident_conversion - baseline_conversion)
        * baseline_aov
    )
    order_value_effect = (
        incident_sessions
        * incident_conversion
        * (incident_aov - baseline_aov)
    )
    total_effect = traffic_effect + conversion_effect + order_value_effect
    observed_change = incident_gmv - baseline_gmv
    if not math.isclose(total_effect, observed_change, abs_tol=0.01):
        raise ArithmeticError("GMV decomposition does not reconcile to observed change.")

    return {
        "traffic": traffic_effect,
        "conversion": conversion_effect,
        "order_value": order_value_effect,
        "sum": total_effect,
        "observed_change": observed_change,
    }


def estimate_version_shortfall(
    target_sessions: float,
    target_orders: float,
    target_gmv: float,
    comparison_sessions: float,
    comparison_orders: float,
    observed_gmv_drop: float,
) -> dict[str, float]:
    if min(target_sessions, target_orders, comparison_sessions, comparison_orders) <= 0:
        raise ValueError("Version groups must have positive sessions and orders.")

    target_rate = target_orders / target_sessions
    comparison_rate = comparison_orders / comparison_sessions
    expected_orders = target_sessions * comparison_rate
    missing_orders = expected_orders - target_orders
    target_aov = target_gmv / target_orders
    missing_gmv = missing_orders * target_aov

    return {
        "orders_per_session": target_rate,
        "comparison_orders_per_session": comparison_rate,
        "counterfactual_expected_orders": expected_orders,
        "estimated_missing_orders": missing_orders,
        "estimated_missing_gmv_inr": missing_gmv,
        "estimated_share_of_observed_gmv_drop": (
            missing_gmv / abs(observed_gmv_drop) if observed_gmv_drop else 0.0
        ),
    }


def _read_rows(database_path: Path, query: str) -> list[sqlite3.Row]:
    database_uri = database_path.resolve().as_uri() + "?mode=ro"
    with sqlite3.connect(database_uri, uri=True) as connection:
        connection.row_factory = sqlite3.Row
        return connection.execute(query).fetchall()


def analyze_week21(database_path: Path = DEFAULT_DATABASE_PATH) -> dict[str, object]:
    if not database_path.is_file():
        raise FileNotFoundError(f"Analytics database not found: {database_path}")

    city_week_rows = _read_rows(database_path, CITY_WEEK_SQL)
    if not city_week_rows:
        raise ValueError("No city-week data found for analysis weeks 20 and 21.")

    city_weeks: dict[str, dict[int, sqlite3.Row]] = defaultdict(dict)
    for row in city_week_rows:
        city = row["city_name"]
        week = row["analysis_week"]
        if week in city_weeks[city]:
            raise ValueError(f"Duplicate city-week row: {city}, week {week}.")
        city_weeks[city][week] = row
    for city, weeks in city_weeks.items():
        if set(weeks) != {BASELINE_WEEK, INCIDENT_WEEK}:
            raise ValueError(f"City {city} must have weeks 20 and 21.")
    if CITY_NAME not in city_weeks:
        raise ValueError(f"{CITY_NAME} is missing from the city-week panel.")

    city_comparison = []
    for city, weeks in sorted(city_weeks.items()):
        baseline = weeks[BASELINE_WEEK]
        incident = weeks[INCIDENT_WEEK]
        baseline_orders = baseline["delivered_orders"]
        incident_orders = incident["delivered_orders"]
        baseline_sessions = baseline["sessions"]
        incident_sessions = incident["sessions"]
        baseline_gmv = baseline["delivered_gmv_inr"]
        incident_gmv = incident["delivered_gmv_inr"]
        if min(baseline_orders, incident_orders, baseline_sessions, incident_sessions) <= 0:
            raise ValueError(f"City {city} has a zero denominator in the comparison.")
        baseline_aov = baseline_gmv / baseline_orders
        incident_aov = incident_gmv / incident_orders
        city_comparison.append(
            {
                "city": city,
                "week20_gmv_inr": baseline_gmv,
                "week21_gmv_inr": incident_gmv,
                "gmv_change_inr": incident_gmv - baseline_gmv,
                "gmv_change_pct": incident_gmv / baseline_gmv - 1,
                "orders_change_pct": incident_orders / baseline_orders - 1,
                "sessions_change_pct": incident_sessions / baseline_sessions - 1,
                "aov_change_pct": incident_aov / baseline_aov - 1,
            }
        )

    kolkata_weeks = city_weeks[CITY_NAME]
    baseline = kolkata_weeks[BASELINE_WEEK]
    incident = kolkata_weeks[INCIDENT_WEEK]
    decomposition = decompose_gmv(
        baseline["sessions"],
        baseline["delivered_orders"],
        baseline["delivered_gmv_inr"],
        incident["sessions"],
        incident["delivered_orders"],
        incident["delivered_gmv_inr"],
    )
    app_sessions_rows = _read_rows(database_path, APP_SESSIONS_SQL)
    app_order_rows = _read_rows(database_path, APP_ORDERS_SQL)
    app_groups: dict[tuple[int, str, str], dict[str, float]] = defaultdict(
        lambda: {"sessions": 0.0, "delivered_orders": 0.0, "gmv_inr": 0.0}
    )
    for row in app_sessions_rows:
        app_groups[
            (row["analysis_week"], row["platform"], row["app_version"])
        ]["sessions"] = row["sessions"]
    for row in app_order_rows:
        group = app_groups[
            (row["analysis_week"], row["platform"], row["app_version"])
        ]
        group["delivered_orders"] = row["delivered_orders"]
        group["gmv_inr"] = row["gmv_inr"]

    version_detail = []
    for (week, platform, app_version), values in sorted(app_groups.items()):
        sessions = values["sessions"]
        orders = values["delivered_orders"]
        version_detail.append(
            {
                "analysis_week": week,
                "platform": platform,
                "app_version": app_version,
                "sessions": int(sessions),
                "delivered_orders": int(orders),
                "gmv_inr": values["gmv_inr"],
                "orders_per_session": orders / sessions if sessions else None,
            }
        )

    version_groups = {
        (row["analysis_week"], row["platform"], row["app_version"]): row
        for row in version_detail
    }
    target_key = (INCIDENT_WEEK, "android", LOW_CONVERSION_VERSION)
    comparison_key = (INCIDENT_WEEK, "android", COMPARISON_VERSION)
    previous_key = (BASELINE_WEEK, "android", PREVIOUS_VERSION)
    missing_groups = [
        key
        for key in (target_key, comparison_key, previous_key)
        if key not in version_groups
    ]
    if missing_groups:
        raise ValueError(f"Required Kolkata app-version groups are missing: {missing_groups}")

    target = version_groups[target_key]
    comparison = version_groups[comparison_key]
    previous = version_groups[previous_key]
    observed_gmv_drop = baseline["delivered_gmv_inr"] - incident["delivered_gmv_inr"]
    version_impact = estimate_version_shortfall(
        target["sessions"],
        target["delivered_orders"],
        target["gmv_inr"],
        comparison["sessions"],
        comparison["delivered_orders"],
        observed_gmv_drop,
    )
    kolkata = {
        "gmv_week20_inr": baseline["delivered_gmv_inr"],
        "gmv_week21_inr": incident["delivered_gmv_inr"],
        "gmv_change_inr": incident["delivered_gmv_inr"] - baseline["delivered_gmv_inr"],
        "gmv_change_pct": incident["delivered_gmv_inr"] / baseline["delivered_gmv_inr"] - 1,
        "orders_week20": baseline["delivered_orders"],
        "orders_week21": incident["delivered_orders"],
        "orders_change_pct": incident["delivered_orders"] / baseline["delivered_orders"] - 1,
        "sessions_week20": baseline["sessions"],
        "sessions_week21": incident["sessions"],
        "sessions_change_pct": incident["sessions"] / baseline["sessions"] - 1,
        "aov_week20_inr": baseline["delivered_gmv_inr"] / baseline["delivered_orders"],
        "aov_week21_inr": incident["delivered_gmv_inr"] / incident["delivered_orders"],
        "aov_change_pct": (
            incident["delivered_gmv_inr"] / incident["delivered_orders"]
        ) / (
            baseline["delivered_gmv_inr"] / baseline["delivered_orders"]
        ) - 1,
        "mean_rain_week20_mm": baseline["mean_rain_mm"],
        "mean_rain_week21_mm": incident["mean_rain_mm"],
        "decomposition_inr": decomposition,
        "android_7_4_0": {
            "sessions": target["sessions"],
            "delivered_orders": target["delivered_orders"],
            **version_impact,
            "week21_android_7_4_1_orders_per_session": version_impact[
                "comparison_orders_per_session"
            ],
            "week20_android_7_3_5_orders_per_session": previous[
                "orders_per_session"
            ],
        },
        "app_version_detail": version_detail,
    }
    all_india = {
        week: sum(
            city_weeks[city][week]["delivered_gmv_inr"] for city in city_weeks
        )
        for week in (BASELINE_WEEK, INCIDENT_WEEK)
    }

    return {
        "analysis_week_definition": "Monday 2026-04-06 anchored, seven-day analysis weeks",
        "week_20_dates": ["2026-08-17", "2026-08-23"],
        "week_21_dates": ["2026-08-24", "2026-08-30"],
        "city_comparison": city_comparison,
        "kolkata": kolkata,
        "all_india": {
            "gmv_week20_inr": all_india[BASELINE_WEEK],
            "gmv_week21_inr": all_india[INCIDENT_WEEK],
            "gmv_change_inr": all_india[INCIDENT_WEEK] - all_india[BASELINE_WEEK],
            "gmv_change_pct": all_india[INCIDENT_WEEK] / all_india[BASELINE_WEEK] - 1,
        },
        "decomposition_method": (
            "Sequential exact decomposition: traffic first, then orders per session, "
            "then delivered net order value."
        ),
        "counterfactual_method": (
            "Apply Kolkata week-21 Android 7.4.1 orders-per-session to Android 7.4.0 "
            "sessions; value estimated missing orders at the 7.4.0 delivered AOV."
        ),
        "sql": {
            "city_week": CITY_WEEK_SQL.strip(),
            "app_sessions": APP_SESSIONS_SQL.strip(),
            "app_delivered_orders": APP_ORDERS_SQL.strip(),
        },
        "interpretation": (
            "The Kolkata week-21 drop is concentrated in Android 7.4.0, whose "
            "orders-per-session rate is far below 7.4.1 in the same city and week. "
            "Applying the 7.4.1 aggregate rate to 7.4.0 sessions estimates the "
            "potential shortfall; this is a segment counterfactual, not proof of "
            "causality. Rainfall also rose sharply, and session-level data cannot "
            "separate version effects from user mix or other concurrent changes."
        ),
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Reproduce the week-21 GMV decomposition and segment analysis."
    )
    parser.add_argument("--database", type=Path, default=DEFAULT_DATABASE_PATH)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT_PATH)
    args = parser.parse_args()

    results = analyze_week21(args.database)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(results, indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    kolkata = results["kolkata"]
    print(f"Root-cause results: {args.output}")
    print(
        f"Kolkata GMV change: INR {kolkata['gmv_change_inr']:,.0f}; "
        f"Android {LOW_CONVERSION_VERSION} estimated shortfall: "
        f"{kolkata['android_7_4_0']['estimated_missing_orders']:,.0f} orders, "
        f"INR {kolkata['android_7_4_0']['estimated_missing_gmv_inr']:,.0f} "
        f"({kolkata['android_7_4_0']['estimated_share_of_observed_gmv_drop']:.1%} "
        "of the observed drop; descriptive counterfactual)."
    )


if __name__ == "__main__":
    main()
