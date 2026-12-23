import argparse
import json
import math
import random
import sqlite3
from pathlib import Path
from statistics import mean
from typing import Mapping, Sequence


ROOT_DIR = Path(__file__).resolve().parents[2]
DEFAULT_DATABASE_PATH = ROOT_DIR / "data" / "processed" / "boost.sqlite"
DEFAULT_OUTPUT_PATH = ROOT_DIR / "outputs" / "incrementality.json"
TREATMENT_CITIES = ("Bengaluru", "Chennai", "Hyderabad", "Pune")
PRE_WEEKS = tuple(range(1, 9))
POST_WEEKS = tuple(range(9, 17))
DEFAULT_BOOTSTRAP_REPLICATES = 10_000
DEFAULT_RANDOM_SEED = 20261222
INPUT_SQL = """
SELECT city.city_name, weekly.analysis_week, weekly.delivered_orders,
       weekly.delivered_gmv_inr, weekly.sessions, weekly.valid_spend_inr,
       weekly.attributed_gmv_inr
FROM fact_city_week AS weekly
JOIN dim_city AS city USING (city_id)
WHERE weekly.analysis_week BETWEEN 1 AND 16
ORDER BY city.city_name, weekly.analysis_week
"""

MetricPanel = Mapping[str, Mapping[int, float]]


def _percentile(values: Sequence[float], probability: float) -> float:
    if not values:
        raise ValueError("Cannot calculate a percentile from no samples.")
    if not 0 <= probability <= 1:
        raise ValueError("Percentile probability must be between 0 and 1.")

    ordered = sorted(values)
    position = (len(ordered) - 1) * probability
    lower = math.floor(position)
    upper = math.ceil(position)
    fraction = position - lower
    return ordered[lower] + fraction * (ordered[upper] - ordered[lower])


def _city_slope(values: Mapping[int, float], weeks: Sequence[int]) -> float:
    week_mean = mean(weeks)
    value_mean = mean(values[week] for week in weeks)
    denominator = sum((week - week_mean) ** 2 for week in weeks)
    return sum(
        (week - week_mean) * (values[week] - value_mean) for week in weeks
    ) / denominator


def estimate_metric(
    panel: MetricPanel,
    treated_cities: Sequence[str],
    pre_weeks: Sequence[int],
    post_weeks: Sequence[int],
    bootstrap_replicates: int,
    random_seed: int,
) -> dict[str, float | list[float]]:
    if bootstrap_replicates <= 0:
        raise ValueError("Bootstrap replicates must be a positive integer.")

    treated = tuple(sorted(treated_cities))
    controls = tuple(sorted(set(panel) - set(treated)))
    if not treated or not controls:
        raise ValueError("Both treatment and control cities are required.")

    required_weeks = set(pre_weeks) | set(post_weeks)
    for city in (*treated, *controls):
        missing_weeks = required_weeks - set(panel[city])
        if missing_weeks:
            raise ValueError(
                f"City {city} is missing analysis weeks: "
                + ", ".join(map(str, sorted(missing_weeks)))
            )

    city_changes = {
        city: mean(panel[city][week] for week in post_weeks)
        - mean(panel[city][week] for week in pre_weeks)
        for city in (*treated, *controls)
    }
    city_pretrend_slopes = {
        city: _city_slope(panel[city], pre_weeks)
        for city in (*treated, *controls)
    }
    treated_change = mean(city_changes[city] for city in treated)
    control_change = mean(city_changes[city] for city in controls)
    estimate = treated_change - control_change
    pretrend_difference = mean(city_pretrend_slopes[city] for city in treated) - mean(
        city_pretrend_slopes[city] for city in controls
    )

    rng = random.Random(random_seed)
    bootstrap_estimates = []
    bootstrap_pretrends = []
    for _ in range(bootstrap_replicates):
        sampled_treated = rng.choices(treated, k=len(treated))
        sampled_controls = rng.choices(controls, k=len(controls))
        bootstrap_estimates.append(
            mean(city_changes[city] for city in sampled_treated)
            - mean(city_changes[city] for city in sampled_controls)
        )
        bootstrap_pretrends.append(
            mean(city_pretrend_slopes[city] for city in sampled_treated)
            - mean(city_pretrend_slopes[city] for city in sampled_controls)
        )

    return {
        "estimate_per_city_week": estimate,
        "ci95_per_city_week": [
            _percentile(bootstrap_estimates, 0.025),
            _percentile(bootstrap_estimates, 0.975),
        ],
        "treated_mean_change_per_week": treated_change,
        "control_mean_change_per_week": control_change,
        "pretrend_slope_difference_per_week": pretrend_difference,
        "pretrend_ci95_per_week": [
            _percentile(bootstrap_pretrends, 0.025),
            _percentile(bootstrap_pretrends, 0.975),
        ],
    }


def _load_city_week_rows(database_path: Path) -> list[sqlite3.Row]:
    if not database_path.is_file():
        raise FileNotFoundError(f"Analytics database not found: {database_path}")
    database_uri = database_path.resolve().as_uri() + "?mode=ro"
    with sqlite3.connect(database_uri, uri=True) as connection:
        connection.row_factory = sqlite3.Row
        rows = connection.execute(INPUT_SQL).fetchall()
    if not rows:
        raise ValueError("No city-week data found for analysis weeks 1 through 16.")
    return rows


def analyze_incrementality(
    database_path: Path = DEFAULT_DATABASE_PATH,
    bootstrap_replicates: int = DEFAULT_BOOTSTRAP_REPLICATES,
    random_seed: int = DEFAULT_RANDOM_SEED,
) -> dict[str, object]:
    rows = _load_city_week_rows(database_path)
    city_names = sorted({row["city_name"] for row in rows})
    if not set(TREATMENT_CITIES).issubset(city_names):
        raise ValueError("One or more early-rollout treatment cities are missing.")

    expected_weeks = set(PRE_WEEKS) | set(POST_WEEKS)
    city_rows = {city: {} for city in city_names}
    for row in rows:
        city = row["city_name"]
        week = row["analysis_week"]
        if week in city_rows[city]:
            raise ValueError(f"Duplicate city-week row: {city}, week {week}.")
        city_rows[city][week] = row
    for city, weeks in city_rows.items():
        if set(weeks) != expected_weeks:
            raise ValueError(
                f"City {city} must have one row for each of weeks 1 through 16."
            )

    outcome_columns = {
        "delivered_orders": "delivered_orders",
        "delivered_gmv_inr": "delivered_gmv_inr",
        "sessions": "sessions",
    }
    outcomes = {
        outcome: {
            city: {
                week: float(city_rows[city][week][column])
                for week in expected_weeks
            }
            for city in city_names
        }
        for outcome, column in outcome_columns.items()
    }
    effects = {
        outcome: estimate_metric(
            panel,
            TREATMENT_CITIES,
            PRE_WEEKS,
            POST_WEEKS,
            bootstrap_replicates,
            random_seed,
        )
        for outcome, panel in outcomes.items()
    }

    scale = len(TREATMENT_CITIES) * len(POST_WEEKS)
    for outcome, result in effects.items():
        estimate = float(result["estimate_per_city_week"])
        interval = result["ci95_per_city_week"]
        result["incremental_total"] = estimate * scale
        result["incremental_total_ci95"] = [
            float(interval[0]) * scale,
            float(interval[1]) * scale,
        ]

    treatment_period_rows = [
        city_rows[city][week]
        for city in TREATMENT_CITIES
        for week in POST_WEEKS
    ]
    valid_spend = sum(row["valid_spend_inr"] for row in treatment_period_rows)
    attributed_revenue = sum(
        row["attributed_gmv_inr"] for row in treatment_period_rows
    )
    if valid_spend <= 0:
        raise ValueError("Treatment-period valid click spend must be positive.")

    incremental_gmv = float(effects["delivered_gmv_inr"]["incremental_total"])
    incremental_gmv_ci = effects["delivered_gmv_inr"]["incremental_total_ci95"]
    incremental_orders = float(
        effects["delivered_orders"]["incremental_total"]
    )
    incremental_orders_ci = effects["delivered_orders"][
        "incremental_total_ci95"
    ]
    pretrends = {
        outcome: {
            "slope_difference_per_week": float(
                result["pretrend_slope_difference_per_week"]
            ),
            "city_bootstrap_ci95": result["pretrend_ci95_per_week"],
            "ci_includes_zero": (
                float(result["pretrend_ci95_per_week"][0]) <= 0
                <= float(result["pretrend_ci95_per_week"][1])
            ),
        }
        for outcome, result in effects.items()
    }

    return {
        "method": (
            "Balanced city-week difference-in-differences with city and week "
            "fixed effects"
        ),
        "treatment_cities": list(TREATMENT_CITIES),
        "treatment_period_weeks": [POST_WEEKS[0], POST_WEEKS[-1]],
        "control_cities": [city for city in city_names if city not in TREATMENT_CITIES],
        "control_cities_launch_week": 17,
        "pre_period_weeks": [PRE_WEEKS[0], PRE_WEEKS[-1]],
        "treated_city_weeks": scale,
        "bootstrap": {
            "method": (
                "Percentile cluster bootstrap, resampling cities with replacement "
                "within treatment and control strata"
            ),
            "replicates": bootstrap_replicates,
            "random_seed": random_seed,
            "confidence_level": 0.95,
            "percentile_interpolation": "linear",
            "resampling_unit": "city",
        },
        "effects": effects,
        "pretrend_slope_differences": pretrends,
        "valid_click_spend_in_treatment_period_inr": valid_spend,
        "attributed_revenue_in_treatment_period_inr": attributed_revenue,
        "incremental_orders": incremental_orders,
        "incremental_orders_ci95": incremental_orders_ci,
        "incremental_gmv_inr": incremental_gmv,
        "incremental_gmv_ci95_inr": incremental_gmv_ci,
        "incremental_roas": incremental_gmv / valid_spend,
        "incremental_roas_ci95": [
            float(incremental_gmv_ci[0]) / valid_spend,
            float(incremental_gmv_ci[1]) / valid_spend,
        ],
        "same_period_naive_attributed_roas": attributed_revenue / valid_spend,
        "sql": INPUT_SQL.strip(),
        "caveats": [
            "The rollout comparison estimates a city-level launch effect, not an advertiser-level treatment effect.",
            "Only nine cities (four early rollout and five later rollout) are available; city-bootstrap confidence intervals are unstable with so few clusters.",
            "Parallel pre-trends are assessed over only eight pre-treatment weeks and do not prove the assumption.",
            "Incremental ROAS is estimated net GMV divided by valid click spend; it is not the attributed ROAS reported by sales.",
            "The city-level design does not isolate concurrent city-specific shocks; interpret the estimates as directional.",
        ],
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Reproduce the staggered-rollout difference-in-differences analysis."
    )
    parser.add_argument("--database", type=Path, default=DEFAULT_DATABASE_PATH)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT_PATH)
    parser.add_argument(
        "--bootstrap-replicates",
        type=int,
        default=DEFAULT_BOOTSTRAP_REPLICATES,
    )
    parser.add_argument("--seed", type=int, default=DEFAULT_RANDOM_SEED)
    args = parser.parse_args()

    results = analyze_incrementality(
        database_path=args.database,
        bootstrap_replicates=args.bootstrap_replicates,
        random_seed=args.seed,
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(results, indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    print(f"Incrementality results: {args.output}")
    print(
        f"Estimated incremental orders: {results['incremental_orders']:.1f} "
        f"(95% CI {results['incremental_orders_ci95'][0]:.1f} to "
        f"{results['incremental_orders_ci95'][1]:.1f})"
    )
    print(
        f"Incremental ROAS: {results['incremental_roas']:.2f}x "
        f"(95% CI {results['incremental_roas_ci95'][0]:.2f}x to "
        f"{results['incremental_roas_ci95'][1]:.2f}x); same-period "
        f"attributed ROAS: {results['same_period_naive_attributed_roas']:.2f}x"
    )


if __name__ == "__main__":
    main()
