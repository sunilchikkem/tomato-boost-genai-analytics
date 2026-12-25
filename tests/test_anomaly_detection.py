import pandas as pd
import pytest

from src.analytics.anomaly_detection import detect_city_week_anomalies


def test_flags_a_large_change_against_eight_prior_weeks() -> None:
    frame = pd.DataFrame(
        [
            {
                "city_name": "Kolkata",
                "analysis_week": week,
                "delivered_gmv_inr": value,
                "delivered_orders": orders,
                "sessions": 1000,
            }
            for week, value, orders in [
                (1, 98_000, 98),
                (2, 99_000, 99),
                (3, 100_000, 100),
                (4, 101_000, 101),
                (5, 102_000, 102),
                (6, 99_000, 99),
                (7, 101_000, 101),
                (8, 100_000, 100),
                (9, 80_000, 80),
            ]
        ]
    )

    alerts = detect_city_week_anomalies(frame)

    gmv_alert = alerts.loc[alerts["metric"] == "Delivered GMV"].iloc[0]
    assert gmv_alert["analysis_week"] == 9
    assert gmv_alert["baseline_median"] == 100_000
    assert gmv_alert["change_pct"] == pytest.approx(-0.2)
    assert gmv_alert["robust_z"] < -3


def test_flat_history_flags_large_change_without_infinite_score() -> None:
    frame = pd.DataFrame(
        [
            {
                "city_name": "Pune",
                "analysis_week": week,
                "delivered_gmv_inr": 100 if week < 9 else 70,
                "delivered_orders": 10,
                "sessions": 100,
            }
            for week in range(1, 10)
        ]
    )

    alerts = detect_city_week_anomalies(frame)

    gmv_alert = alerts.loc[alerts["metric"] == "Delivered GMV"].iloc[0]
    assert gmv_alert["change_pct"] == pytest.approx(-0.3)
    assert pd.isna(gmv_alert["robust_z"])


def test_rejects_duplicate_city_week_rows() -> None:
    frame = pd.DataFrame(
        [
            {
                "city_name": "Pune",
                "analysis_week": 1,
                "delivered_gmv_inr": 100,
                "delivered_orders": 10,
                "sessions": 100,
            }
        ]
        * 2
    )

    with pytest.raises(ValueError, match="one row per city and week"):
        detect_city_week_anomalies(frame)
