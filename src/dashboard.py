import sqlite3
from pathlib import Path

import pandas as pd
import streamlit as st


ROOT_DIR = Path(__file__).resolve().parents[1]
DATABASE_PATH = ROOT_DIR / "data" / "processed" / "boost.sqlite"


@st.cache_data
def load_city_week() -> pd.DataFrame:
    if not DATABASE_PATH.exists():
        raise FileNotFoundError(
            f"Analytics database not found: {DATABASE_PATH}. "
            "Build the warehouse before starting the dashboard."
        )

    database_uri = DATABASE_PATH.as_uri() + "?mode=ro"
    with sqlite3.connect(database_uri, uri=True) as connection:
        return pd.read_sql_query(
            """
            SELECT
                city.city_name,
                weekly.analysis_week,
                weekly.delivered_orders,
                weekly.delivered_gmv_inr,
                weekly.sessions,
                weekly.valid_clicks,
                weekly.valid_spend_inr,
                weekly.impressions,
                weekly.attributed_orders,
                weekly.attributed_gmv_inr
            FROM fact_city_week AS weekly
            JOIN dim_city AS city USING (city_id)
            ORDER BY weekly.analysis_week, city.city_name
            """,
            connection,
        )


st.set_page_config(page_title="Boost Analytics", layout="wide")
st.title("Boost | Ads performance")

city_week = load_city_week()
cities = ["All cities"] + sorted(city_week["city_name"].unique().tolist())
selected_city = st.sidebar.selectbox("City", cities)
week_min = int(city_week["analysis_week"].min())
week_max = int(city_week["analysis_week"].max())
selected_weeks = st.sidebar.slider(
    "Analysis weeks",
    min_value=week_min,
    max_value=week_max,
    value=(week_min, week_max),
)

filtered_city_week = city_week.loc[
    city_week["analysis_week"].between(selected_weeks[0], selected_weeks[1])
]

if selected_city == "All cities":
    weekly = (
        filtered_city_week.groupby("analysis_week", as_index=False)
        .sum(numeric_only=True)
        .sort_values("analysis_week")
    )
else:
    weekly = (
        filtered_city_week.loc[filtered_city_week["city_name"] == selected_city]
        .drop(columns="city_name")
        .sort_values("analysis_week")
    )

total_gmv = weekly["delivered_gmv_inr"].sum()
total_orders = weekly["delivered_orders"].sum()
total_spend = weekly["valid_spend_inr"].sum()
total_clicks = weekly["valid_clicks"].sum()
total_impressions = weekly["impressions"].sum()
total_attributed_orders = weekly["attributed_orders"].sum()
total_attributed_gmv = weekly["attributed_gmv_inr"].sum()

roas = total_attributed_gmv / total_spend if total_spend else 0
ctr = total_clicks / total_impressions if total_impressions else 0
conversion_rate = total_attributed_orders / total_clicks if total_clicks else 0

gmv_col, orders_col, spend_col, roas_col = st.columns(4)
gmv_col.metric("Delivered GMV", f"INR {total_gmv:,.0f}")
orders_col.metric("Delivered orders", f"{total_orders:,.0f}")
spend_col.metric("Valid ad spend", f"INR {total_spend:,.0f}")
roas_col.metric("Attributed ROAS", f"{roas:.2f}x")

ctr_col, conversion_col = st.columns(2)
ctr_col.metric("Click-through rate", f"{ctr:.2%}")
conversion_col.metric("Attributed order rate", f"{conversion_rate:.2%}")

gmv_chart, ads_chart = st.columns(2)
with gmv_chart:
    st.subheader("Weekly delivered GMV")
    st.line_chart(
        weekly.set_index("analysis_week")[
            ["delivered_gmv_inr", "attributed_gmv_inr"]
        ]
    )

with ads_chart:
    st.subheader("Weekly valid ad spend")
    st.bar_chart(weekly.set_index("analysis_week")[["valid_spend_inr"]])

st.subheader("Weekly metrics")
st.dataframe(weekly, width="stretch", hide_index=True)