"""Scenario-based spend allocation and rolling-origin GMV forecasting."""
from __future__ import annotations

import math

import numpy as np
import pandas as pd


def optimize_budget(
    city_week: pd.DataFrame,
    budget: float,
    max_shift: float = 0.30,
    incremental_factor: float = 0.50 / 3.55,
    history: int = 8,
) -> pd.DataFrame:
    """Maximize a concave log response under city bounds and a fixed budget.

    Response at baseline equals observed attributed GMV times incremental_factor.
    The log curve is an assumed scenario, not an estimated causal response.
    """
    required = {"city_name", "analysis_week", "valid_spend_inr", "attributed_gmv_inr"}
    if not required.issubset(city_week.columns):
        raise ValueError("Missing city-week spend or attributed GMV columns.")
    if not (math.isfinite(budget) and budget >= 0 and 0 <= max_shift < 1
            and math.isfinite(incremental_factor) and incremental_factor >= 0 and history >= 1):
        raise ValueError("Invalid budget, shift, incrementality factor or history.")
    if city_week.empty or city_week.duplicated(["city_name", "analysis_week"]).any():
        raise ValueError("Expected unique, nonempty city-week data.")
    values = city_week[["valid_spend_inr", "attributed_gmv_inr"]].to_numpy(dtype=float)
    if not np.isfinite(values).all() or (values < 0).any():
        raise ValueError("Spend and GMV must be finite and nonnegative.")
    recent = city_week[city_week.analysis_week > city_week.analysis_week.max() - history]
    base = recent.groupby("city_name", as_index=False)[
        ["valid_spend_inr", "attributed_gmv_inr"]
    ].mean().sort_values("city_name").reset_index(drop=True)
    spend = base.valid_spend_inr.to_numpy(dtype=float)
    gmv = base.attributed_gmv_inr.to_numpy(dtype=float)
    eligible = (spend > 0) & (gmv > 0)
    if not eligible.any():
        raise ValueError("No cities with positive spend and attributed GMV.")
    # Cities without a response estimate retain their baseline allocation.
    lower = np.where(eligible, spend * (1 - max_shift), spend)
    upper = np.where(eligible, spend * (1 + max_shift), spend)
    if budget < lower.sum() - 1e-6 or budget > upper.sum() + 1e-6:
        raise ValueError(f"Budget must be between ₹{lower.sum():,.2f} and ₹{upper.sum():,.2f} for these bounds.")
    target = float(np.clip(budget, lower.sum(), upper.sum()))
    # For f(x)=factor*GMV*log(1+x/spend)/log(2), solve f'(x)=lambda.
    scale = incremental_factor * gmv / np.log(2)
    if incremental_factor == 0:
        # Any feasible allocation is optimal when all predicted returns are zero.
        allocation = lower.copy()
        remaining = target - allocation.sum()
        room = upper - lower
        if room.sum() > 0:
            allocation += remaining * room / room.sum()
    else:
        lo, hi = 0.0, float(np.max(scale[eligible] / (lower[eligible] + spend[eligible]))) * 2
        for _ in range(120):
            price = (lo + hi) / 2
            candidate = lower.copy()
            candidate[eligible] = np.clip(scale[eligible] / price - spend[eligible],
                                          lower[eligible], upper[eligible])
            if candidate.sum() > target:
                lo = price
            else:
                hi = price
        allocation = candidate
    result = pd.DataFrame({"city": base.city_name, "baseline_spend_inr": spend,
                           "recommended_spend_inr": allocation,
                           "move_spend_inr": allocation - spend,
                           "attributed_roas": np.divide(gmv, spend, out=np.zeros_like(gmv), where=spend > 0),
                           "baseline_incremental_gmv_inr": np.where(eligible, gmv * incremental_factor, 0)})
    predicted = np.zeros_like(gmv)
    predicted[eligible] = scale[eligible] * np.log1p(allocation[eligible] / spend[eligible])
    result["scenario_incremental_gmv_inr"] = predicted
    return result.sort_values("move_spend_inr", ascending=False).reset_index(drop=True)


def _predict(history: np.ndarray, horizon: int) -> np.ndarray:
    """Linear trend over recent weeks with a damped future slope."""
    y = history[-12:]
    x = np.arange(len(y), dtype=float)
    slope, intercept = np.polyfit(x, y, 1)
    steps = np.cumsum(0.8 ** np.arange(1, horizon + 1))
    return np.maximum(0, intercept + slope * (len(y) - 1) + slope * steps)


def forecast_gmv(city_week: pd.DataFrame, horizon: int = 4) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Forecast total delivered GMV with empirical rolling-origin error intervals.

    Intervals use absolute errors at each horizon, calibrated on past origins.
    Their nominal 80% level is descriptive and is not guaranteed out of sample.
    """
    required = {"analysis_week", "delivered_gmv_inr"}
    if not required.issubset(city_week.columns) or city_week.empty or not 1 <= horizon <= 8:
        raise ValueError("Provide GMV data and a horizon from 1 to 8 weeks.")
    values = city_week.delivered_gmv_inr.to_numpy(dtype=float)
    if not np.isfinite(values).all() or (values < 0).any():
        raise ValueError("GMV must be finite and nonnegative.")
    series = city_week.groupby("analysis_week")["delivered_gmv_inr"].sum().sort_index()
    weeks = series.index.to_numpy(dtype=int)
    y = series.to_numpy(dtype=float)
    if len(y) < 8 + horizon or not np.all(np.diff(weeks) == 1):
        raise ValueError("Forecast requires consecutive weeks and at least 8 + horizon observations.")
    errors: list[list[float]] = [[] for _ in range(horizon)]
    records = []
    for origin in range(8, len(y)):
        available = min(horizon, len(y) - origin)
        prediction = _predict(y[:origin], available)
        for step in range(available):
            error = float(y[origin + step] - prediction[step])
            errors[step].append(abs(error))
            records.append({"origin_week": int(weeks[origin - 1]), "target_week": int(weeks[origin + step]),
                            "horizon": step + 1, "actual_inr": y[origin + step],
                            "forecast_inr": prediction[step], "absolute_error_inr": abs(error)})
    prediction = _predict(y, horizon)
    rows = []
    for step in range(horizon):
        radius = float(np.quantile(errors[step], 0.8, method="higher"))
        rows.append({"analysis_week": int(weeks[-1] + step + 1), "forecast_inr": prediction[step],
                     "lower_80_inr": max(0, prediction[step] - radius),
                     "upper_80_inr": prediction[step] + radius,
                     "calibration_samples": len(errors[step])})
    return pd.DataFrame(rows), pd.DataFrame(records)
