import pandas as pd


def query_chart_data(results: pd.DataFrame) -> tuple[pd.DataFrame, str]:
    """Separate a result's category from numeric measures for chart rendering."""
    numeric = [column for column in results.columns
               if pd.api.types.is_numeric_dtype(results[column])]
    if results.empty or not numeric:
        return pd.DataFrame(), "none"
    if len(results) > 1 and len(results.columns) > 1:
        first = results.columns[0]
        category = first if ("week" in first.casefold() or "date" in first.casefold()) else next(
            (column for column in results.columns if column not in numeric), first
        )
        measures = [column for column in numeric if column != category]
        if not measures:
            return pd.DataFrame(), "none"
        kind = "line" if "week" in category.casefold() or "date" in category.casefold() else "bar"
        return results.set_index(category)[measures], kind
    if len(results) > 1:
        return results[numeric], "line"
    data = results.loc[0, numeric].to_frame("Value")
    data.index.name = "Metric"
    return data, "bar"
