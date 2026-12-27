import numpy as np
import pandas as pd
import pytest

from src.analytics.planning import forecast_gmv, optimize_budget


def sample_data():
    return pd.DataFrame([
        {"city_name": city, "analysis_week": week, "valid_spend_inr": 100.0,
         "attributed_gmv_inr": 100.0 * rate, "delivered_gmv_inr": 1000 + week * 10}
        for week in range(1, 27) for city, rate in [("A", 2), ("B", 5), ("C", 1)]
    ])


def test_budget_reallocates_within_bounds_and_improves_scenario():
    plan = optimize_budget(sample_data(), 300, max_shift=0.3, incremental_factor=0.2)
    indexed = plan.set_index("city")
    assert plan.recommended_spend_inr.sum() == pytest.approx(300)
    assert plan.recommended_spend_inr.between(70 - 1e-8, 130 + 1e-8).all()
    assert indexed.loc["B", "move_spend_inr"] > 0
    assert indexed.loc["C", "move_spend_inr"] < 0
    assert plan.scenario_incremental_gmv_inr.sum() >= plan.baseline_incremental_gmv_inr.sum()


def test_budget_constraints_and_zero_factor():
    with pytest.raises(ValueError, match="Budget must be between"):
        optimize_budget(sample_data(), 1000)
    plan = optimize_budget(sample_data(), 300, incremental_factor=0)
    assert plan.recommended_spend_inr.sum() == pytest.approx(300)
    assert plan.scenario_incremental_gmv_inr.sum() == 0
    fixed = optimize_budget(sample_data(), 300, max_shift=0)
    assert np.allclose(fixed.move_spend_inr, 0)


def test_forecast_intervals_and_rolling_origins():
    forecast, backtest = forecast_gmv(sample_data(), horizon=4)
    assert forecast.analysis_week.tolist() == [27, 28, 29, 30]
    assert (forecast.lower_80_inr <= forecast.forecast_inr).all()
    assert (forecast.upper_80_inr >= forecast.forecast_inr).all()
    assert (backtest.target_week > backtest.origin_week).all()
    assert forecast.calibration_samples.min() > 0


def test_forecast_rejects_missing_weeks():
    data = sample_data().query("analysis_week != 12")
    with pytest.raises(ValueError, match="consecutive"):
        forecast_gmv(data)
