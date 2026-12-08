import os
from datetime import date

import altair as alt
import httpx
import pandas as pd
import streamlit as st

API_URL = os.environ.get("API_URL", "http://localhost:8000")

METRICS = {
    "visitors": "Visitors",
    "sessions": "Sessions",
    "views": "Views",
    "carts": "Add to cart",
    "orders": "Orders",
    "purchases": "Items purchased",
    "buyers": "Buyers",
}

st.set_page_config(page_title="DataMetric", layout="wide")
st.title("DataMetric")


@st.cache_data(ttl=60)
def fetch(path: str, params: dict | None = None):
    response = httpx.get(f"{API_URL}{path}", params=params, timeout=30)
    response.raise_for_status()
    return response.json()


def line_chart(df: pd.DataFrame, columns: list[str], fmt: str):
    long = df.melt("period", columns, var_name="metric", value_name="value")
    long["metric"] = long["metric"].replace(METRICS)
    chart = (
        alt.Chart(long)
        .mark_line(point=len(df) <= 40)
        .encode(
            x=alt.X("period:T", title=None),
            y=alt.Y("value:Q", title=None, axis=alt.Axis(format=fmt)),
            color=alt.Color("metric:N", title=None, legend=alt.Legend(orient="top")),
            tooltip=["period:T", "metric:N", alt.Tooltip("value:Q", format=fmt)],
        )
        .properties(height=360)
        .interactive(bind_y=False)
    )
    return chart


def kpi(col, label: str, row: dict, fmt: str) -> None:
    delta = None
    if row["change"] is not None:
        delta = f"{row['change']:+.1%}"
    col.metric(label, fmt.format(row["current"]), delta)


try:
    bounds = fetch("/stat/range")
    first = date.fromisoformat(bounds["start"])
    last = date.fromisoformat(bounds["end"])

    st.sidebar.header("Filters")
    picked = st.sidebar.date_input(
        "Period", (first, last), min_value=first, max_value=last
    )
    if len(picked) == 2:
        start, end = picked
    else:
        start = end = picked[0]
    freq = st.sidebar.radio("Granularity", ["day", "week", "month"], horizontal=True)
    window = 1
    if freq == "day":
        window = st.sidebar.slider("Moving average, days", 1, 28, 7)

    params = {"start": start.isoformat(), "end": end.isoformat()}
    kpis = {row["metric"]: row for row in fetch("/stat/compare", params)}

    st.caption(
        f"{start:%d %b %Y} – {end:%d %b %Y}, change vs previous period of equal length"
    )
    col1, col2, col3 = st.columns(3)
    kpi(col1, "Visitors", kpis["visitors"], "{:,.0f}")
    kpi(col2, "Orders", kpis["orders"], "{:,.0f}")
    kpi(col3, "Buyers", kpis["buyers"], "{:,.0f}")
    col1, col2, col3 = st.columns(3)
    kpi(col1, "Session conversion", kpis["purchase_rate"], "{:.2%}")
    kpi(col2, "Cart -> purchase", kpis["cart_to_purchase"], "{:.1%}")
    kpi(col3, "Items per order", kpis["items_per_order"], "{:.2f}")

    st.divider()

    df = pd.DataFrame(fetch("/stat/dynamics", {**params, "freq": freq}))
    if df.empty:
        st.info("No data for the selected period")
        st.stop()
    df["period"] = pd.to_datetime(df["period"])

    tab1, tab2, tab3, tab4 = st.tabs(["Dynamics", "Conversion", "Funnel", "Overview"])

    with tab1:
        picked_metrics = st.multiselect(
            "Metrics",
            list(METRICS),
            default=["visitors", "sessions"],
            format_func=lambda m: METRICS[m],
        )
        if picked_metrics:
            smooth = df[["period"] + picked_metrics].copy()
            smooth[picked_metrics] = (
                smooth[picked_metrics].rolling(window, min_periods=1).mean()
            )
            st.altair_chart(line_chart(smooth, picked_metrics, ",.0f"), width="stretch")
            if window > 1:
                st.caption(f"{window}-day moving average")
        else:
            st.info("Select at least one metric")

    with tab2:
        rates = df[["period", "cart_rate", "purchase_rate", "cart_to_purchase"]].copy()
        rate_cols = ["cart_rate", "purchase_rate", "cart_to_purchase"]
        rates[rate_cols] = rates[rate_cols].rolling(window, min_periods=1).mean()
        rates = rates.rename(
            columns={
                "cart_rate": "Session -> cart",
                "purchase_rate": "Session -> purchase",
                "cart_to_purchase": "Cart -> purchase",
            }
        )
        col1, col2 = st.columns(2)
        col1.altair_chart(
            line_chart(rates, ["Session -> cart", "Session -> purchase"], ".2%"),
            width="stretch",
        )
        col2.altair_chart(
            line_chart(rates, ["Cart -> purchase"], ".1%"), width="stretch"
        )

    with tab3:
        sessions = kpis["sessions"]["current"]
        funnel = pd.DataFrame(
            {
                "step": ["Sessions", "Added to cart", "Purchased"],
                "sessions": [
                    sessions,
                    sessions * kpis["cart_rate"]["current"],
                    sessions * kpis["purchase_rate"]["current"],
                ],
            }
        )
        funnel["share"] = funnel["sessions"] / sessions
        funnel["label"] = funnel.apply(
            lambda r: f"{r['sessions']:,.0f} ({r['share']:.2%})", axis=1
        )
        bars = (
            alt.Chart(funnel)
            .mark_bar(color="#2F5D8A")
            .encode(
                x=alt.X("sessions:Q", title="sessions"),
                y=alt.Y("step:N", sort=None, title=None),
                tooltip=[
                    "step",
                    alt.Tooltip("sessions:Q", format=",.0f"),
                    alt.Tooltip("share:Q", format=".2%"),
                ],
            )
        )
        text = bars.mark_text(align="left", dx=4, color="#9AA5B1").encode(
            text="label:N"
        )
        st.altair_chart((bars + text).properties(height=200), width="stretch")

    with tab4:
        summary = fetch("/stat/summary")
        col1, col2, col3 = st.columns(3)
        col1.metric("Cart abandonment", f"{summary['cart_abandonment_rate']:.1%}")
        col2.metric("Avg session, min", f"{summary['session_duration_avg'] / 60:.1f}")
        col3.metric(
            "Avg events per session", f"{summary['events_per_session_avg']:.2f}"
        )

        st.subheader("Top categories by purchases")
        categories = pd.DataFrame(fetch("/stat/purchases-by-category"))
        chart = (
            alt.Chart(categories)
            .mark_bar(color="#2F5D8A")
            .encode(
                x=alt.X("purchases:Q", title="items purchased"),
                y=alt.Y("category_id:N", sort="-x", title="category"),
                tooltip=["category_id", "purchases"],
            )
            .properties(height=420)
        )
        st.altair_chart(chart, width="stretch")
        st.caption("Whole period")

    with st.expander("Data"):
        st.dataframe(df, width="stretch", hide_index=True)
        st.download_button(
            "Download CSV", df.to_csv(index=False), "dynamics.csv", "text/csv"
        )

except httpx.RequestError:
    st.error(
        f"Could not connect to the API at {API_URL}. Make sure the service is running"
    )
except httpx.HTTPStatusError as exc:
    st.error(f"API returned an error: {exc.response.status_code} {exc.response.text}")
