import pandas as pd

from src.analytics.charting import query_chart_data


def test_numeric_week_category_is_excluded_from_measures():
    data = pd.DataFrame({"analysis_week": [1, 2], "gmv": [100, 120]})
    chart, kind = query_chart_data(data)
    assert kind == "line"
    assert chart.index.tolist() == [1, 2]
    assert chart.columns.tolist() == ["gmv"]


def test_category_and_scalar_results():
    chart, kind = query_chart_data(pd.DataFrame({"city": ["A", "B"], "gmv": [1, 2]}))
    assert kind == "bar" and chart.index.tolist() == ["A", "B"]
    chart, kind = query_chart_data(pd.DataFrame({"gmv": [10]}))
    assert kind == "bar" and chart.loc["gmv", "Value"] == 10
