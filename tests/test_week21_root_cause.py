import os
from pathlib import Path

import pytest

from src.analytics.analyze_week21_root_cause import (
    analyze_week21,
    decompose_gmv,
    estimate_version_shortfall,
)

ROOT_DIR = Path(__file__).resolve().parents[1]
DATABASE_PATH = Path(
    os.environ.get(
        "BOOST_DATABASE_PATH",
        str(ROOT_DIR / "data" / "processed" / "boost.sqlite"),
    )
).resolve()


def test_gmv_decomposition_reconciles_traffic_conversion_and_order_value():
    result = decompose_gmv(
        baseline_sessions=100,
        baseline_orders=20,
        baseline_gmv=2_000,
        incident_sessions=120,
        incident_orders=30,
        incident_gmv=3_600,
    )

    assert result["traffic"] == pytest.approx(400)
    assert result["conversion"] == pytest.approx(600)
    assert result["order_value"] == pytest.approx(600)
    assert result["sum"] == pytest.approx(1_600)
    assert result["sum"] == pytest.approx(result["observed_change"])


def test_version_counterfactual_uses_comparison_rate_and_target_aov():
    result = estimate_version_shortfall(
        target_sessions=1_000,
        target_orders=90,
        target_gmv=45_000,
        comparison_sessions=1_000,
        comparison_orders=180,
        observed_gmv_drop=90_000,
    )

    assert result["counterfactual_expected_orders"] == pytest.approx(180)
    assert result["estimated_missing_orders"] == pytest.approx(90)
    assert result["estimated_missing_gmv_inr"] == pytest.approx(45_000)
    assert result["estimated_share_of_observed_gmv_drop"] == pytest.approx(0.5)


def test_decomposition_rejects_zero_denominators():
    with pytest.raises(ValueError, match="positive sessions"):
        decompose_gmv(0, 1, 100, 1, 1, 100)


def test_week21_analysis_finds_and_sizes_the_kolkata_segment_drop():
    if not DATABASE_PATH.exists():
        pytest.skip("The prepared warehouse is not present.")

    results = analyze_week21(DATABASE_PATH)
    kolkata = results["kolkata"]
    decomposition = kolkata["decomposition_inr"]
    version_impact = kolkata["android_7_4_0"]

    assert kolkata["gmv_change_inr"] == -391_147
    assert decomposition["sum"] == pytest.approx(
        decomposition["observed_change"], abs=0.01
    )
    assert version_impact["estimated_missing_orders"] == pytest.approx(
        596.35, abs=0.005
    )
    assert version_impact["estimated_missing_gmv_inr"] == pytest.approx(333_849.31)
    assert version_impact["estimated_share_of_observed_gmv_drop"] == pytest.approx(
        0.8535, abs=0.0001
    )
