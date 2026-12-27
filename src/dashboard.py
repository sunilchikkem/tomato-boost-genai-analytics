import sqlite3
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import pandas as pd
import streamlit as st
from streamlit.errors import StreamlitSecretNotFoundError

from src.analytics.ai_analyst import (
    AnalystError,
    AnalystResult,
    answer_question,
    configure_from_secrets,
)
from src.analytics.anomaly_detection import detect_city_week_anomalies
from src.analytics.planning import forecast_gmv, optimize_budget
from src.analytics.ensure_warehouse import ensure_warehouse


DATABASE_PATH = ROOT_DIR / "data" / "processed" / "boost.sqlite"


def render_budget_planner(city_week: pd.DataFrame) -> None:
    st.subheader("Budget optimiser")
    st.caption("Weekly city-level scenario using the latest eight weeks. Recommendations are simulated and do not change campaigns.")
    recent = city_week[city_week.analysis_week > city_week.analysis_week.max() - 8]
    baseline = recent.groupby("city_name").valid_spend_inr.mean().sum()
    shift = st.slider("Maximum city spend change (%)", 0, 50, 30) / 100
    factor = st.number_input("Incremental / attributed GMV assumption", 0.0, 2.0,
                             float(0.50 / 3.55), 0.01, format="%.3f")
    st.metric("Baseline weekly spend", f"₹{baseline:,.0f}")
    try:
        plan = optimize_budget(city_week, float(baseline), shift, factor)
    except ValueError as error:
        st.warning(str(error))
        return
    current = plan.baseline_incremental_gmv_inr.sum()
    proposed = plan.scenario_incremental_gmv_inr.sum()
    a, b, c = st.columns(3)
    a.metric("Baseline scenario GMV", f"₹{current:,.0f}")
    b.metric("Optimised scenario GMV", f"₹{proposed:,.0f}")
    c.metric("Scenario gain", f"₹{proposed - current:,.0f}")
    st.bar_chart(plan.set_index("city")[["baseline_spend_inr", "recommended_spend_inr"]])
    st.dataframe(plan, hide_index=True, width="stretch")
    st.caption("Positive move_spend_inr means add spend. The assumed diminishing-return curve and shared incrementality factor are not measured city-level causal effects. Adjust assumptions before acting.")


def render_forecast(city_week: pd.DataFrame) -> None:
    st.subheader("Delivered GMV forecast")
    cities = ["All cities", *sorted(city_week.city_name.unique().tolist())]
    city = st.selectbox("Forecast market", cities)
    horizon = st.slider("Forecast weeks", 1, 8, 4)
    data = city_week if city == "All cities" else city_week[city_week.city_name == city]
    try:
        forecast, backtest = forecast_gmv(data, horizon)
    except ValueError as error:
        st.warning(str(error))
        return
    history = data.groupby("analysis_week").delivered_gmv_inr.sum().sort_index()
    chart = forecast.set_index("analysis_week")[["forecast_inr", "lower_80_inr", "upper_80_inr"]].copy()
    chart = chart.join(history.rename("actual_inr"), how="outer").sort_index()
    st.line_chart(chart)
    st.dataframe(forecast, hide_index=True, width="stretch")
    mae = backtest.absolute_error_inr.mean()
    st.metric("Rolling backtest mean absolute error", f"₹{mae:,.0f}")
    with st.expander("Backtest results"):
        st.dataframe(backtest, hide_index=True, width="stretch")
    st.caption("Bounds use the 80th percentile of historical rolling-origin absolute errors for each horizon. Coverage is approximate and may change with market conditions.")


def _read_query(
    query: str,
    params: dict[str, str | int] | None = None,
) -> pd.DataFrame:
    if not DATABASE_PATH.exists():
        raise FileNotFoundError(
            f"Analytics database not found: {DATABASE_PATH}. "
            "Build the warehouse before starting the dashboard."
        )

    database_uri = DATABASE_PATH.as_uri() + "?mode=ro"
    with sqlite3.connect(database_uri, uri=True) as connection:
        return pd.read_sql_query(query, connection, params=params)


def render_ai_analyst() -> None:
    st.markdown(
        "Ask a Boost metric question. Curated project questions work without a "
        "model; other questions use the configured OpenAI-compatible model."
    )
    with st.form("ai_analyst_form"):
        question = st.text_area(
            "Question",
            placeholder="For example: What was total GMV over the six months?",
            max_chars=1000,
        )
        submitted = st.form_submit_button("Ask")

    if submitted:
        try:
            st.session_state["ai_analyst_result"] = answer_question(question)
        except (AnalystError, FileNotFoundError, ValueError) as error:
            st.error(str(error))
            st.session_state.pop("ai_analyst_result", None)

    result: AnalystResult | None = st.session_state.get("ai_analyst_result")
    if result is None:
        return

    st.markdown("#### Answer")
    st.write(result.answer)
    if result.value is not None:
        st.metric("Headline value", result.value)
    if not result.sql:
        return

    st.markdown("#### SQL")
    st.code(result.sql, language="sql")
    results = pd.DataFrame(result.rows, columns=result.columns)
    if results.empty:
        st.info("The read-only query returned no rows.")
        return

    st.markdown("#### Query result and chart")
    st.dataframe(results, width="stretch", hide_index=True)
    numeric_columns = [
        column
        for column in results.columns
        if pd.api.types.is_numeric_dtype(results[column])
    ]
    if not numeric_columns:
        st.info("This result has no numeric measure to chart.")
        return
    if len(results) > 1 and len(results.columns) > 1:
        category = results.columns[0]
        chart_data = results.set_index(category)[numeric_columns]
        if "week" in category.casefold() or "date" in category.casefold():
            st.line_chart(chart_data)
        else:
            st.bar_chart(chart_data)
    else:
        chart_data = results.loc[0, numeric_columns].to_frame("Value")
        chart_data.index.name = "Metric"
        st.bar_chart(chart_data)


@st.cache_data
def load_city_week() -> pd.DataFrame:
    return _read_query(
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
        """
    )


@st.cache_data
def load_restaurants() -> pd.DataFrame:
    return _read_query(
        """
        WITH valid_spend AS (
            SELECT restaurant_id, SUM(cost_inr) AS lifetime_valid_spend_inr
            FROM fact_ad_clicks
            WHERE valid_campaign_click = 1
            GROUP BY restaurant_id
        )
        SELECT restaurant.restaurant_id, restaurant.name,
               restaurant.city_id, city.city_name,
               COALESCE(spend.lifetime_valid_spend_inr, 0)
                   AS lifetime_valid_spend_inr
        FROM dim_restaurant AS restaurant
        JOIN dim_city AS city USING (city_id)
        LEFT JOIN valid_spend AS spend USING (restaurant_id)
        WHERE EXISTS (
            SELECT 1
            FROM dim_campaign AS campaign
            WHERE campaign.restaurant_id = restaurant.restaurant_id
        )
        ORDER BY COALESCE(spend.lifetime_valid_spend_inr, 0) DESC,
                 restaurant.name, restaurant.restaurant_id
        """
    )


@st.cache_data
def load_restaurant_orders(
    restaurant_id: str,
    first_week: int,
    last_week: int,
) -> pd.DataFrame:
    return _read_query(
        """
        SELECT date_dim.analysis_week,
               COUNT(*) AS delivered_orders,
               SUM(orders.gmv_inr) AS delivered_gmv_inr
        FROM fact_orders AS orders
        JOIN dim_date AS date_dim USING (date_key)
        WHERE orders.restaurant_id = :restaurant_id
          AND orders.status = 'delivered'
          AND date_dim.analysis_week BETWEEN :first_week AND :last_week
        GROUP BY date_dim.analysis_week
        ORDER BY date_dim.analysis_week
        """,
        {
            "restaurant_id": restaurant_id,
            "first_week": first_week,
            "last_week": last_week,
        },
    )


@st.cache_data
def load_restaurant_campaign_weeks(
    restaurant_id: str,
    first_week: int,
    last_week: int,
) -> pd.DataFrame:
    return _read_query(
        """
        WITH click_week AS (
            SELECT clicks.campaign_id, date_dim.analysis_week,
                   COUNT(*) AS valid_clicks,
                   SUM(clicks.cost_inr) AS valid_spend_inr
            FROM fact_ad_clicks AS clicks
            JOIN dim_date AS date_dim USING (date_key)
            WHERE clicks.restaurant_id = :restaurant_id
              AND clicks.valid_campaign_click = 1
              AND date_dim.analysis_week BETWEEN :first_week AND :last_week
            GROUP BY clicks.campaign_id, date_dim.analysis_week
        ),
        impression_week AS (
            SELECT impressions.campaign_id, date_dim.analysis_week,
                   SUM(impressions.impressions) AS impressions
            FROM fact_ad_impressions AS impressions
            JOIN dim_campaign AS campaign USING (campaign_id)
            JOIN dim_date AS date_dim USING (date_key)
            WHERE campaign.restaurant_id = :restaurant_id
              AND impressions.valid_campaign_day = 1
              AND date_dim.analysis_week BETWEEN :first_week AND :last_week
            GROUP BY impressions.campaign_id, date_dim.analysis_week
        ),
        attributed_week AS (
            SELECT clicks.campaign_id, click_date.analysis_week,
                   COUNT(*) AS attributed_orders,
                   SUM(orders.gmv_inr) AS attributed_gmv_inr
            FROM fact_attributed_orders AS attributed
            JOIN fact_orders AS orders USING (order_id)
            JOIN fact_ad_clicks AS clicks USING (click_id)
            JOIN dim_date AS click_date ON click_date.date_key = clicks.date_key
            WHERE clicks.restaurant_id = :restaurant_id
              AND clicks.valid_campaign_click = 1
              AND click_date.analysis_week BETWEEN :first_week AND :last_week
            GROUP BY clicks.campaign_id, click_date.analysis_week
        ),
        campaign_activity AS (
            SELECT campaign_id, analysis_week FROM click_week
            UNION
            SELECT campaign_id, analysis_week FROM impression_week
            UNION
            SELECT campaign_id, analysis_week FROM attributed_week
        )
        SELECT activity.analysis_week, campaign.campaign_id,
               campaign.objective, campaign.start_date, campaign.end_date,
               COALESCE(clicks.valid_clicks, 0) AS valid_clicks,
               COALESCE(clicks.valid_spend_inr, 0) AS valid_spend_inr,
               COALESCE(impressions.impressions, 0) AS impressions,
               COALESCE(attributed.attributed_orders, 0) AS attributed_orders,
               COALESCE(attributed.attributed_gmv_inr, 0)
                   AS attributed_gmv_inr
        FROM campaign_activity AS activity
        JOIN dim_campaign AS campaign USING (campaign_id)
        LEFT JOIN click_week AS clicks
          ON clicks.campaign_id = activity.campaign_id
         AND clicks.analysis_week = activity.analysis_week
        LEFT JOIN impression_week AS impressions
          ON impressions.campaign_id = activity.campaign_id
         AND impressions.analysis_week = activity.analysis_week
        LEFT JOIN attributed_week AS attributed
          ON attributed.campaign_id = activity.campaign_id
         AND attributed.analysis_week = activity.analysis_week
        ORDER BY activity.analysis_week, campaign.campaign_id
        """,
        {
            "restaurant_id": restaurant_id,
            "first_week": first_week,
            "last_week": last_week,
        },
    )


def render_ads_team_dashboard(city_week: pd.DataFrame) -> None:
    st.subheader("Ads team | Market performance")
    city_filter, week_filter = st.columns(2)
    cities = ["All cities"] + sorted(city_week["city_name"].unique().tolist())
    selected_city = city_filter.selectbox("City", cities, key="ads_city")
    week_min = int(city_week["analysis_week"].min())
    week_max = int(city_week["analysis_week"].max())
    selected_weeks = week_filter.slider(
        "Analysis weeks",
        min_value=week_min,
        max_value=week_max,
        value=(week_min, week_max),
        key="ads_weeks",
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

    st.subheader("Weekly market metrics")
    st.dataframe(weekly, width="stretch", hide_index=True)


def render_anomaly_alerts(city_week: pd.DataFrame) -> None:
    st.subheader("Anomaly alerts | City-week triage")
    st.caption(
        "Flags unusual changes in delivered GMV, delivered orders, or sessions "
        "against each city's prior eight weeks."
    )
    alerts = detect_city_week_anomalies(city_week)
    if alerts.empty:
        st.info("No city-week metric alerts meet the current detection rule.")
        return

    city_filter, week_filter = st.columns(2)
    cities = ["All cities"] + sorted(alerts["city_name"].unique().tolist())
    selected_city = city_filter.selectbox(
        "City", cities, key="anomaly_city"
    )
    week_min = int(city_week["analysis_week"].min())
    week_max = int(city_week["analysis_week"].max())
    selected_weeks = week_filter.slider(
        "Analysis weeks",
        min_value=week_min,
        max_value=week_max,
        value=(week_min, week_max),
        key="anomaly_weeks",
    )
    filtered = alerts.loc[
        alerts["analysis_week"].between(selected_weeks[0], selected_weeks[1])
    ]
    if selected_city != "All cities":
        filtered = filtered.loc[filtered["city_name"] == selected_city]
    if filtered.empty:
        st.success("No alerts for this city and week range.")
        return

    alert_count, city_count = st.columns(2)
    alert_count.metric("Flagged city-week metrics", len(filtered))
    city_count.metric("Cities with alerts", filtered["city_name"].nunique())

    display = filtered.copy()

    def format_metric_value(row: pd.Series, column: str) -> str:
        value = float(row[column])
        if row["metric"] == "Delivered GMV":
            return f"INR {value:,.0f}"
        return f"{value:,.0f}"

    display["Observed"] = display.apply(
        lambda row: format_metric_value(row, "observed_value"), axis=1
    )
    display["Prior 8-week median"] = display.apply(
        lambda row: format_metric_value(row, "baseline_median"), axis=1
    )
    display["Change vs baseline"] = display["change_pct"].map(
        lambda value: f"{value:+.1%}"
    )
    display["Robust z-score"] = display["robust_z"].map(
        lambda value: "n/a (flat history)"
        if pd.isna(value)
        else f"{value:+.2f}"
    )
    display = display[
        [
            "city_name",
            "analysis_week",
            "metric",
            "Observed",
            "Prior 8-week median",
            "Change vs baseline",
            "Robust z-score",
        ]
    ].rename(
        columns={
            "city_name": "City",
            "analysis_week": "Week",
            "metric": "Metric",
        }
    )
    st.dataframe(display, width="stretch", hide_index=True)
    st.caption(
        "Alert rule: absolute change of at least 15% and absolute robust z-score "
        "of at least 3, using 0.6745 x deviation / median absolute deviation. "
        "If the baseline has zero variation, a 15% change is flagged with no "
        "robust score. The first eight weeks have no trailing baseline."
    )
    st.info(
        "These are statistical triage signals, not causal explanations. Check "
        "app-version, weather, campaign, and operational context before acting."
    )


def render_restaurant_dashboard() -> None:
    st.subheader("Restaurant | Your Boost performance")
    restaurants = load_restaurants()
    if restaurants.empty:
        st.info("No restaurants are available in the warehouse.")
        return

    restaurants["label"] = (
        restaurants["name"]
        + " ("
        + restaurants["restaurant_id"]
        + ") — "
        + restaurants["city_name"]
    )
    labels = restaurants["label"].tolist()
    selected_label = st.selectbox("Restaurant", labels, key="restaurant_id")
    selected_restaurant = restaurants.loc[
        restaurants["label"] == selected_label
    ].iloc[0]
    restaurant_id = str(selected_restaurant["restaurant_id"])

    week_min, week_max = 1, 26
    selected_weeks = st.slider(
        "Analysis weeks",
        min_value=week_min,
        max_value=week_max,
        value=(week_min, week_max),
        key="restaurant_weeks",
    )
    first_week, last_week = selected_weeks
    st.caption(
        f"{selected_restaurant['name']} · {selected_restaurant['city_name']} · "
        f"Weeks {first_week}–{last_week}"
    )

    order_weeks = load_restaurant_orders(
        restaurant_id,
        first_week,
        last_week,
    )
    campaign_weeks = load_restaurant_campaign_weeks(
        restaurant_id,
        first_week,
        last_week,
    )

    total_orders = int(order_weeks["delivered_orders"].sum())
    total_gmv = float(order_weeks["delivered_gmv_inr"].sum())
    average_order_value = total_gmv / total_orders if total_orders else 0
    total_spend = float(campaign_weeks["valid_spend_inr"].sum())
    total_clicks = int(campaign_weeks["valid_clicks"].sum())
    total_impressions = int(campaign_weeks["impressions"].sum())
    attributed_orders = int(campaign_weeks["attributed_orders"].sum())
    attributed_gmv = float(campaign_weeks["attributed_gmv_inr"].sum())
    ctr = total_clicks / total_impressions if total_impressions else 0
    attributed_roas = attributed_gmv / total_spend if total_spend else 0

    st.markdown("#### Restaurant sales")
    sales_gmv, sales_orders, sales_aov = st.columns(3)
    sales_gmv.metric("Delivered GMV", f"INR {total_gmv:,.0f}")
    sales_orders.metric("Delivered orders", f"{total_orders:,}")
    sales_aov.metric("Average order value", f"INR {average_order_value:,.2f}")

    st.markdown("#### Boost campaign performance")
    spend_col, clicks_col, impressions_col, ctr_col = st.columns(4)
    spend_col.metric("Valid click spend", f"INR {total_spend:,.2f}")
    clicks_col.metric("Valid clicks", f"{total_clicks:,}")
    impressions_col.metric("Valid impressions", f"{total_impressions:,}")
    ctr_col.metric("Click-through rate", f"{ctr:.2%}")

    attributed_order_col, attributed_gmv_col, roas_col = st.columns(3)
    attributed_order_col.metric("Attributed delivered orders", f"{attributed_orders:,}")
    attributed_gmv_col.metric("Attributed net GMV", f"INR {attributed_gmv:,.2f}")
    roas_col.metric("Attributed ROAS", f"{attributed_roas:.2f}x")
    st.caption(
        "Sales metrics use order dates. Boost clicks, spend, impressions, and "
        "attributed orders are grouped by click week; attributed orders use the "
        "warehouse's seven-day last-click rule. Attribution is not incremental lift."
    )

    if campaign_weeks.empty:
        st.info("No valid Boost campaign activity for this restaurant and week range.")
    else:
        weekly_campaign = (
            campaign_weeks.groupby("analysis_week", as_index=False)[
                [
                    "valid_spend_inr",
                    "attributed_gmv_inr",
                    "valid_clicks",
                    "impressions",
                    "attributed_orders",
                ]
            ]
            .sum()
            .sort_values("analysis_week")
        )
        performance_chart, orders_chart, gmv_chart = st.columns(3)
        with performance_chart:
            st.markdown("##### Weekly Boost spend and attributed GMV")
            st.line_chart(
                weekly_campaign.set_index("analysis_week")[
                    ["valid_spend_inr", "attributed_gmv_inr"]
                ]
            )
        with orders_chart:
            st.markdown("##### Weekly delivered orders")
            if order_weeks.empty:
                st.info("No delivered orders in this week range.")
            else:
                st.line_chart(
                    order_weeks.set_index("analysis_week")[
                        ["delivered_orders"]
                    ]
                )
        with gmv_chart:
            st.markdown("##### Weekly delivered GMV")
            if order_weeks.empty:
                st.info("No delivered orders in this week range.")
            else:
                st.line_chart(
                    order_weeks.set_index("analysis_week")[
                        ["delivered_gmv_inr"]
                    ]
                )

        campaign_summary = (
            campaign_weeks.groupby(
                ["campaign_id", "objective", "start_date", "end_date"],
                as_index=False,
            )[
                [
                    "valid_clicks",
                    "valid_spend_inr",
                    "impressions",
                    "attributed_orders",
                    "attributed_gmv_inr",
                ]
            ]
            .sum()
        )
        campaign_summary["ctr_pct"] = (
            campaign_summary["valid_clicks"]
            / campaign_summary["impressions"].replace(0, pd.NA)
            * 100
        )
        campaign_summary["attributed_roas"] = (
            campaign_summary["attributed_gmv_inr"]
            / campaign_summary["valid_spend_inr"].replace(0, pd.NA)
        )
        campaign_summary = campaign_summary.rename(
            columns={
                "campaign_id": "Campaign",
                "objective": "Objective",
                "valid_clicks": "Valid clicks",
                "valid_spend_inr": "Spend (INR)",
                "impressions": "Valid impressions",
                "attributed_orders": "Attributed orders",
                "attributed_gmv_inr": "Attributed GMV (INR)",
                "ctr_pct": "CTR (%)",
                "attributed_roas": "Attributed ROAS",
            }
        )
        st.markdown("##### Campaign breakdown")
        st.dataframe(
            campaign_summary.sort_values("Spend (INR)", ascending=False),
            width="stretch",
            hide_index=True,
        )


st.set_page_config(page_title="Boost Analytics", layout="wide")
try:
    configure_from_secrets(dict(st.secrets))
except StreamlitSecretNotFoundError:
    pass
st.title("Boost | Ads performance")
st.caption("Attributed ROAS is not incremental ROAS.")

with st.spinner("Preparing the analytics warehouse on first start..."):
    ensure_warehouse(DATABASE_PATH)

city_week = load_city_week()
ads_tab, restaurant_tab, anomaly_tab, analyst_tab, budget_tab, forecast_tab = st.tabs(
    [
        "Ads team dashboard",
        "Restaurant dashboard",
        "Anomaly alerts",
        "AI analyst",
        "Budget optimiser",
        "GMV forecast",
    ]
)
with ads_tab:
    render_ads_team_dashboard(city_week)
with restaurant_tab:
    render_restaurant_dashboard()
with anomaly_tab:
    render_anomaly_alerts(city_week)
with analyst_tab:
    render_ai_analyst()
with budget_tab:
    render_budget_planner(city_week)
with forecast_tab:
    render_forecast(city_week)
