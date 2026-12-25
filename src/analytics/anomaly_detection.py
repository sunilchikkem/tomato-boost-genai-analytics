from __future__ import annotations

import math

import pandas as pd


ANOMALY_METRICS = {
    "delivered_gmv_inr": "Delivered GMV",
    "delivered_orders": "Delivered orders",
    "sessions": "Sessions",
}


def detect_city_week_anomalies(
    city_week: pd.DataFrame,
    history_weeks: int = 8,
    minimum_change: float = 0.15,
    robust_z_threshold: float = 3.0,
) -> pd.DataFrame:
    required_columns = {"city_name", "analysis_week", *ANOMALY_METRICS}
    missing_columns = required_columns - set(city_week.columns)
    if missing_columns:
        raise ValueError(
            "City-week data is missing required columns: "
            + ", ".join(sorted(missing_columns))
        )
    if history_weeks < 2:
        raise ValueError("At least two history weeks are required.")
    if not 0 < minimum_change < 1:
        raise ValueError("Minimum change must be a fraction between 0 and 1.")
    if robust_z_threshold <= 0:
        raise ValueError("Robust z-score threshold must be positive.")
    if city_week[list(required_columns)].isna().any().any():
        raise ValueError("City-week data cannot contain null anomaly inputs.")
    if city_week.duplicated(["city_name", "analysis_week"]).any():
        raise ValueError("City-week data must have one row per city and week.")
    for column in ANOMALY_METRICS:
        if not pd.api.types.is_numeric_dtype(city_week[column]):
            raise ValueError(f"Anomaly metric must be numeric: {column}")
        if not city_week[column].map(math.isfinite).all():
            raise ValueError(f"Anomaly metric must be finite: {column}")

    alerts = []
    ordered = city_week.sort_values(["city_name", "analysis_week"])
    for city_name, city_data in ordered.groupby("city_name", sort=True):
        city_data = city_data.reset_index(drop=True)
        for index in range(history_weeks, len(city_data)):
            current = city_data.iloc[index]
            history = city_data.iloc[index - history_weeks : index]
            for column, metric_name in ANOMALY_METRICS.items():
                baseline = float(history[column].median())
                if baseline <= 0:
                    continue
                observed = float(current[column])
                change = observed / baseline - 1
                if abs(change) < minimum_change:
                    continue

                mad = float((history[column] - baseline).abs().median())
                robust_z = (
                    0.6745 * (observed - baseline) / mad if mad else None
                )
                if robust_z is not None and abs(robust_z) < robust_z_threshold:
                    continue
                alerts.append(
                    {
                        "city_name": city_name,
                        "analysis_week": int(current["analysis_week"]),
                        "metric": metric_name,
                        "observed_value": observed,
                        "baseline_median": baseline,
                        "change_pct": change,
                        "robust_z": robust_z,
                    }
                )

    columns = [
        "city_name",
        "analysis_week",
        "metric",
        "observed_value",
        "baseline_median",
        "change_pct",
        "robust_z",
    ]
    if not alerts:
        return pd.DataFrame(columns=columns)
    return (
        pd.DataFrame(alerts, columns=columns)
        .assign(severity=lambda frame: frame["change_pct"].abs())
        .sort_values(
            ["severity", "analysis_week", "city_name"],
            ascending=[False, False, True],
        )
        .drop(columns="severity")
        .reset_index(drop=True)
    )
