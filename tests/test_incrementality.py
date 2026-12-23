from src.analytics.analyze_incrementality import estimate_metric


def test_did_and_pretrend_are_calculated_from_balanced_city_panel():
    panel = {}
    city_effects = {
        "T1": 2.0,
        "T2": 8.0,
        "C1": 0.0,
        "C2": 0.0,
    }
    for city, treatment_effect in city_effects.items():
        is_treated = city.startswith("T")
        panel[city] = {
            week: 100.0 + week * 3.0
            + (treatment_effect if is_treated and week >= 3 else 0.0)
            for week in range(1, 5)
        }

    result = estimate_metric(
        panel=panel,
        treated_cities=("T1", "T2"),
        pre_weeks=(1, 2),
        post_weeks=(3, 4),
        bootstrap_replicates=200,
        random_seed=42,
    )

    assert result["estimate_per_city_week"] == 5.0
    assert result["pretrend_slope_difference_per_week"] == 0.0
    assert result["ci95_per_city_week"] == [2.0, 8.0]
    assert result["pretrend_ci95_per_week"] == [0.0, 0.0]


def test_city_bootstrap_is_reproducible_for_a_fixed_seed():
    panel = {
        "T1": {1: 1.0, 2: 2.0, 3: 6.0, 4: 7.0},
        "T2": {1: 2.0, 2: 4.0, 3: 8.0, 4: 10.0},
        "C1": {1: 1.0, 2: 2.0, 3: 3.0, 4: 4.0},
        "C2": {1: 2.0, 2: 4.0, 3: 5.0, 4: 8.0},
    }
    arguments = {
        "panel": panel,
        "treated_cities": ("T1", "T2"),
        "pre_weeks": (1, 2),
        "post_weeks": (3, 4),
        "bootstrap_replicates": 500,
        "random_seed": 1234,
    }

    first = estimate_metric(**arguments)
    second = estimate_metric(**arguments)

    assert first == second
