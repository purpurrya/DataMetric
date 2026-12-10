import os
from datetime import date, timedelta

import altair as alt
import httpx
import pandas as pd
import streamlit as st

API_URL = os.environ.get("API_URL", "http://localhost:8000")

BLUE = "#2F6FED"
GREY = "#9AA5B1"
RED = "#D9534F"
GREEN = "#2E9E6A"

METRICS = {
    "visitors": "Visitors",
    "sessions": "Sessions",
    "views": "Views",
    "carts": "Add to cart",
    "orders": "Orders",
    "purchases": "Items purchased",
    "buyers": "Buyers",
}
RATES = {
    "purchase_rate": "Session -> purchase",
    "cart_rate": "Session -> cart",
    "cart_to_purchase": "Cart -> purchase",
}
WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]

st.set_page_config(page_title="DataMetric", page_icon=":bar_chart:", layout="wide")

st.markdown(
    """
    <style>
    .block-container {padding-top: 2.2rem;}
    [data-testid="stMetric"] {border-radius: 12px;}
    [data-testid="stMetricValue"] {font-size: 1.9rem;}
    .hero {
        padding: 1.1rem 1.4rem;
        border-radius: 14px;
        background: linear-gradient(120deg, rgba(47,111,237,.18), rgba(46,158,106,.10));
        margin-bottom: 1rem;
    }
    .hero h1 {margin: 0; font-size: 2rem;}
    .hero p {margin: .2rem 0 0 0; opacity: .75;}
    .insight {
        padding: .8rem 1rem;
        border-radius: 12px;
        border: 1px solid rgba(128,128,128,.25);
        height: 100%;
    }
    .insight b {font-size: 1.15rem;}
    .insight span {opacity: .7; font-size: .85rem;}
    </style>
    """,
    unsafe_allow_html=True,
)


@st.cache_data(ttl=60)
def fetch(path: str, params: dict | None = None):
    response = httpx.get(f"{API_URL}{path}", params=params, timeout=60)
    response.raise_for_status()
    return response.json()


def dynamics(start: date, end: date, freq: str) -> pd.DataFrame:
    params = {"start": start.isoformat(), "end": end.isoformat(), "freq": freq}
    df = pd.DataFrame(fetch("/stat/dynamics", params))
    if not df.empty:
        df["period"] = pd.to_datetime(df["period"])
    return df


def insight(col, title: str, value: str, note: str) -> None:
    col.markdown(
        f'<div class="insight"><span>{title}</span><br><b>{value}</b><br>'
        f"<span>{note}</span></div>",
        unsafe_allow_html=True,
    )


def trend_chart(df: pd.DataFrame, label: str, fmt: str, compare: bool):
    brush = alt.selection_interval(encodings=["x"])
    hover = alt.selection_point(
        fields=["period"], nearest=True, on="pointerover", empty=False
    )
    x = alt.X("period:T", title=None, scale=alt.Scale(domain=brush))

    raw = (
        alt.Chart(df)
        .mark_line(color=GREY, opacity=0.6, strokeWidth=1)
        .encode(x=x, y=alt.Y("value:Q", title=None, axis=alt.Axis(format=fmt)))
    )
    smooth = (
        alt.Chart(df).mark_line(color=BLUE, strokeWidth=3).encode(x=x, y="smooth:Q")
    )
    layers = [raw, smooth]
    tooltip = [
        alt.Tooltip("period:T", title="date"),
        alt.Tooltip("value:Q", title=label, format=fmt),
        alt.Tooltip("smooth:Q", title="smoothed", format=fmt),
    ]
    if compare:
        prev = (
            alt.Chart(df)
            .mark_line(color=GREY, strokeDash=[6, 4], strokeWidth=2)
            .encode(x=x, y="prev:Q")
        )
        layers.append(prev)
        tooltip.append(alt.Tooltip("prev:Q", title="previous period", format=fmt))

    rule = (
        alt.Chart(df)
        .mark_rule(color=GREY)
        .encode(
            x=x,
            opacity=alt.condition(hover, alt.value(0.6), alt.value(0)),
            tooltip=tooltip,
        )
        .add_params(hover)
    )
    points = (
        alt.Chart(df)
        .mark_point(size=80, filled=True, color=BLUE)
        .encode(x=x, y="smooth:Q")
        .transform_filter(hover)
    )
    upper = alt.layer(*layers, rule, points).properties(height=330, width="container")

    lower = (
        alt.Chart(df)
        .mark_area(color=BLUE, opacity=0.25, line={"color": BLUE})
        .encode(
            x=alt.X("period:T", title=None),
            y=alt.Y("smooth:Q", title=None, axis=None),
        )
        .add_params(brush)
        .properties(height=60, width="container")
    )
    return alt.vconcat(upper, lower, spacing=6).configure_view(strokeWidth=0)


def sidebar():
    bounds = fetch("/stat/range")
    first = date.fromisoformat(bounds["start"])
    last = date.fromisoformat(bounds["end"])

    st.sidebar.markdown("### Filters")
    preset = st.sidebar.segmented_control(
        "Period",
        ["7d", "30d", "90d", "All", "Custom"],
        default="All",
    )
    if preset == "7d":
        start, end = last - timedelta(days=6), last
    elif preset == "30d":
        start, end = last - timedelta(days=29), last
    elif preset == "90d":
        start, end = last - timedelta(days=89), last
    elif preset == "Custom":
        picked = st.sidebar.date_input(
            "Dates", (first, last), min_value=first, max_value=last
        )
        if len(picked) == 2:
            start, end = picked
        else:
            start = end = picked[0]
    else:
        start, end = first, last
    start = max(start, first)

    freq = st.sidebar.segmented_control(
        "Granularity", ["day", "week", "month"], default="day"
    )
    freq = freq or "day"
    window = 1
    compare = False
    if freq == "day":
        window = st.sidebar.slider("Moving average, days", 1, 28, 7)
        compare = st.sidebar.toggle("Compare with previous period", value=False)
    st.sidebar.caption(f"Data: {first:%d %b %Y} – {last:%d %b %Y}")
    return start, end, freq, window, compare


def overview(start, end, freq, window, compare):
    params = {"start": start.isoformat(), "end": end.isoformat()}
    kpis = {row["metric"]: row for row in fetch("/stat/compare", params)}
    daily = dynamics(start, end, "day")
    if daily.empty:
        st.info("No data for the selected period")
        return

    def card(col, label, key, fmt, spark_col, help_text):
        row = kpis[key]
        delta = None
        if row["change"] is not None:
            delta = f"{row['change']:+.1%}"
        spark = daily[spark_col].rolling(7, min_periods=1).mean().round(4).tolist()
        col.metric(
            label,
            fmt.format(row["current"]),
            delta,
            border=True,
            chart_data=spark,
            chart_type="area",
            help=help_text,
        )

    col1, col2, col3 = st.columns(3)
    card(col1, "Visitors", "visitors", "{:,.0f}", "visitors", "Unique visitors")
    card(col2, "Orders", "orders", "{:,.0f}", "orders", "Unique transactions")
    card(col3, "Buyers", "buyers", "{:,.0f}", "buyers", "Visitors with a purchase")
    col1, col2, col3 = st.columns(3)
    card(
        col1,
        "Session conversion",
        "purchase_rate",
        "{:.2%}",
        "purchase_rate",
        "Sessions with a purchase / all sessions",
    )
    card(
        col2,
        "Cart -> purchase",
        "cart_to_purchase",
        "{:.1%}",
        "cart_to_purchase",
        "Sessions with a purchase / sessions with a cart",
    )
    card(
        col3,
        "Items per order",
        "items_per_order",
        "{:.2f}",
        "purchases",
        "Sparkline: items purchased per day",
    )

    best = daily.loc[daily["orders"].idxmax()]
    weekend = daily[daily["period"].dt.weekday >= 5]["orders"].mean()
    weekdays = daily[daily["period"].dt.weekday < 5]["orders"].mean()
    change = kpis["orders"]["change"]
    col1, col2, col3, col4 = st.columns(4)
    insight(
        col1,
        "Orders per day",
        f"{daily['orders'].mean():,.0f}",
        f"{len(daily)} days in period",
    )
    insight(
        col2,
        "Best day",
        f"{best['orders']:,} orders",
        f"{best['period']:%a, %d %b %Y}",
    )
    if weekdays:
        insight(
            col3,
            "Weekend vs weekdays",
            f"{weekend / weekdays - 1:+.0%}",
            f"{weekend:,.0f} vs {weekdays:,.0f} orders per day",
        )
    insight(
        col4,
        "Orders vs previous period",
        "—" if change is None else f"{change:+.1%}",
        "same number of days before",
    )

    st.markdown("#### Trend")
    left, right = st.columns([3, 1])
    options = {**METRICS, **RATES}
    metric = left.segmented_control(
        "Metric",
        list(options),
        default="orders",
        format_func=lambda m: options[m],
        label_visibility="collapsed",
    )
    metric = metric or "orders"
    right.caption("Drag on the small chart below to zoom, hover for values")

    df = dynamics(start, end, freq)
    data = pd.DataFrame({"period": df["period"], "value": df[metric]})
    data["smooth"] = data["value"].rolling(window, min_periods=1).mean()
    if compare:
        days = (end - start).days + 1
        prev_end = start - timedelta(days=1)
        prev_start = prev_end - timedelta(days=days - 1)
        prev = dynamics(prev_start, prev_end, "day")
        if not prev.empty:
            prev["period"] = prev["period"] + pd.Timedelta(days=days)
            prev["prev"] = prev[metric].rolling(window, min_periods=1).mean()
            data = data.merge(prev[["period", "prev"]], on="period", how="left")
        else:
            compare = False
    fmt = ".2%" if metric in RATES else ",.0f"
    st.altair_chart(trend_chart(data, options[metric], fmt, compare), width="stretch")
    if window > 1:
        st.caption(
            f"Blue: {window}-day moving average, grey: daily values"
            + (", dashed: previous period" if compare else "")
        )


def funnel_page(start, end, freq, window):
    params = {"start": start.isoformat(), "end": end.isoformat()}
    kpis = {row["metric"]: row for row in fetch("/stat/compare", params)}
    sessions = kpis["sessions"]["current"]
    carts = sessions * kpis["cart_rate"]["current"]
    buys = sessions * kpis["purchase_rate"]["current"]

    funnel = pd.DataFrame(
        {
            "step": ["Sessions", "Added to cart", "Purchased"],
            "sessions": [sessions, carts, buys],
            "order": [0, 1, 2],
        }
    )
    funnel["base"] = 1000
    funnel["of_total"] = funnel["sessions"] / sessions
    funnel["of_prev"] = funnel["sessions"] / funnel["sessions"].shift(1).fillna(
        sessions
    )
    funnel["label"] = funnel.apply(
        lambda r: f"{r['sessions']:,.0f}  ·  {r['of_total']:.2%} of sessions", axis=1
    )

    col1, col2, col3 = st.columns(3)
    col1.metric("Sessions", f"{sessions:,.0f}", border=True)
    col2.metric(
        "Reach cart",
        f"{kpis['cart_rate']['current']:.2%}",
        None
        if kpis["cart_rate"]["change"] is None
        else f"{kpis['cart_rate']['change']:+.1%}",
        border=True,
    )
    col3.metric(
        "Cart abandoned",
        f"{1 - kpis['cart_to_purchase']['current']:.1%}",
        None
        if kpis["cart_to_purchase"]["change"] is None
        else f"{-kpis['cart_to_purchase']['change']:+.1%}",
        delta_color="inverse",
        border=True,
    )

    bars = (
        alt.Chart(funnel)
        .mark_bar(cornerRadiusEnd=6, height=38)
        .encode(
            x=alt.X(
                "sessions:Q",
                title=None,
                scale=alt.Scale(type="log", domain=[1000, sessions * 20]),
                axis=alt.Axis(
                    format="~s", grid=False, values=[1000, 10000, 100000, 1000000]
                ),
            ),
            x2="base:Q",
            y=alt.Y(
                "step:N", sort=["Sessions", "Added to cart", "Purchased"], title=None
            ),
            color=alt.Color(
                "step:N",
                scale=alt.Scale(
                    domain=["Sessions", "Added to cart", "Purchased"],
                    range=[GREY, BLUE, GREEN],
                ),
                legend=None,
            ),
            tooltip=[
                "step",
                alt.Tooltip("sessions:Q", format=",.0f"),
                alt.Tooltip("of_total:Q", title="of sessions", format=".2%"),
                alt.Tooltip("of_prev:Q", title="of previous step", format=".1%"),
            ],
        )
    )
    text = bars.mark_text(align="left", dx=6, color=GREY).encode(text="label:N")
    st.altair_chart((bars + text).properties(height=200), width="stretch")

    st.markdown("#### Conversion over time")
    df = dynamics(start, end, freq)
    rates = df[["period"] + list(RATES)].copy()
    rates[list(RATES)] = rates[list(RATES)].rolling(window, min_periods=1).mean()
    long = rates.melt("period", var_name="rate", value_name="value")
    long["rate"] = long["rate"].map(RATES)
    pick = alt.selection_point(fields=["rate"], bind="legend")
    chart = (
        alt.Chart(long)
        .mark_line(strokeWidth=2.5)
        .encode(
            x=alt.X("period:T", title=None),
            y=alt.Y("value:Q", title=None, axis=alt.Axis(format=".1%")),
            color=alt.Color(
                "rate:N",
                title=None,
                legend=alt.Legend(orient="top"),
                scale=alt.Scale(range=[BLUE, GREY, GREEN]),
            ),
            opacity=alt.condition(pick, alt.value(1), alt.value(0.15)),
            tooltip=[
                alt.Tooltip("period:T"),
                "rate:N",
                alt.Tooltip("value:Q", format=".2%"),
            ],
        )
        .add_params(pick)
        .properties(height=320)
    )
    st.altair_chart(chart, width="stretch")
    st.caption("Click a legend item to highlight a line, shift-click to add more")

    st.markdown("#### Conversion by weekday")
    heat = pd.DataFrame(fetch("/stat/heatmap", params))
    by_day = heat.groupby("weekday")[["sessions", "purchases"]].sum().reset_index()
    by_day["rate"] = by_day["purchases"] / by_day["sessions"]
    by_day["day"] = by_day["weekday"].map(lambda d: WEEKDAYS[d - 1])
    avg = by_day["purchases"].sum() / by_day["sessions"].sum()
    bars = (
        alt.Chart(by_day)
        .mark_bar(cornerRadiusTopLeft=6, cornerRadiusTopRight=6)
        .encode(
            x=alt.X("day:N", sort=WEEKDAYS, title=None, axis=alt.Axis(labelAngle=0)),
            y=alt.Y("rate:Q", title=None, axis=alt.Axis(format=".2%")),
            color=alt.condition(alt.datum.rate < avg, alt.value(RED), alt.value(BLUE)),
            tooltip=["day", alt.Tooltip("rate:Q", format=".3%"), "purchases"],
        )
    )
    rule = (
        alt.Chart(pd.DataFrame({"avg": [avg]}))
        .mark_rule(color=GREY, strokeDash=[4, 4])
        .encode(y="avg:Q")
    )
    st.altair_chart((bars + rule).properties(height=260), width="stretch")
    st.caption("Red: below period average (dashed line). Purchase events per session")


def audience_page(start, end, freq):
    params = {"start": start.isoformat(), "end": end.isoformat()}
    heat = pd.DataFrame(fetch("/stat/heatmap", params))
    heat["day"] = heat["weekday"].map(lambda d: WEEKDAYS[d - 1])
    heat["conversion"] = heat["purchases"] / heat["sessions"]

    measure = st.segmented_control(
        "Show",
        ["sessions", "events", "purchases", "conversion"],
        default="sessions",
    )
    measure = measure or "sessions"
    fmt = ".2%" if measure == "conversion" else ",.0f"
    chart = (
        alt.Chart(heat)
        .mark_rect(cornerRadius=3)
        .encode(
            x=alt.X("hour:O", title="hour (UTC)"),
            y=alt.Y("day:N", sort=WEEKDAYS, title=None),
            color=alt.Color(
                f"{measure}:Q",
                scale=alt.Scale(scheme="blues"),
                legend=alt.Legend(format=fmt, title=None),
            ),
            tooltip=[
                "day",
                "hour",
                alt.Tooltip("sessions:Q", format=",.0f"),
                alt.Tooltip("purchases:Q", format=",.0f"),
                alt.Tooltip("conversion:Q", format=".2%"),
            ],
        )
        .properties(height=280)
    )
    st.altair_chart(chart, width="stretch")

    busiest = heat.loc[heat["sessions"].idxmax()]
    quiet = heat.loc[heat["sessions"].idxmin()]
    col1, col2 = st.columns(2)
    insight(
        col1,
        "Peak hour",
        f"{busiest['day']} {busiest['hour']}:00",
        f"{busiest['sessions']:,} sessions",
    )
    insight(
        col2,
        "Quietest hour",
        f"{quiet['day']} {quiet['hour']}:00",
        f"{quiet['sessions']:,} sessions",
    )

    st.markdown("#### New and returning visitors")
    visitors = pd.DataFrame(fetch("/stat/visitors", {**params, "freq": freq}))
    visitors["period"] = pd.to_datetime(visitors["period"])
    visitors["returning_share"] = visitors["returning"] / (
        visitors["new"] + visitors["returning"]
    )
    long = visitors.melt(
        "period", ["new", "returning"], var_name="type", value_name="visitors"
    )
    area = (
        alt.Chart(long)
        .mark_area(opacity=0.85)
        .encode(
            x=alt.X("period:T", title=None),
            y=alt.Y("visitors:Q", stack=True, title=None),
            color=alt.Color(
                "type:N",
                scale=alt.Scale(range=[BLUE, GREEN]),
                legend=alt.Legend(orient="top", title=None),
            ),
            tooltip=[
                alt.Tooltip("period:T"),
                "type",
                alt.Tooltip("visitors:Q", format=","),
            ],
        )
        .properties(height=280)
    )
    st.altair_chart(area, width="stretch")
    st.caption(
        f"Returning visitors: {visitors['returning_share'].mean():.1%} on average"
    )


def products_page(start, end):
    params = {"start": start.isoformat(), "end": end.isoformat()}
    categories = pd.DataFrame(fetch("/stat/categories", {**params, "limit": 20}))
    categories["conversion"] = categories["purchases"] / categories["views"]
    total = categories["purchases"].sum()
    categories["share"] = categories["purchases"] / total

    st.markdown("#### Categories: traffic vs sales")
    pick = alt.selection_point(fields=["category_id"], on="click")
    scatter = (
        alt.Chart(categories)
        .mark_circle(stroke="white", strokeWidth=1)
        .encode(
            x=alt.X("views:Q", title="views", scale=alt.Scale(type="log")),
            y=alt.Y("purchases:Q", title="purchases"),
            size=alt.Size(
                "conversion:Q", legend=None, scale=alt.Scale(range=[80, 900])
            ),
            color=alt.condition(pick, alt.value(BLUE), alt.value(GREY)),
            tooltip=[
                alt.Tooltip("category_id:N", title="category"),
                alt.Tooltip("views:Q", format=","),
                alt.Tooltip("purchases:Q", format=","),
                alt.Tooltip("conversion:Q", format=".2%"),
            ],
        )
        .add_params(pick)
        .properties(height=340)
    )
    bars = (
        alt.Chart(categories)
        .mark_bar(cornerRadiusEnd=4)
        .encode(
            x=alt.X("purchases:Q", title="purchases"),
            y=alt.Y("category_id:N", sort="-x", title=None),
            color=alt.condition(pick, alt.value(BLUE), alt.value(GREY)),
            tooltip=["category_id", "purchases", alt.Tooltip("share:Q", format=".1%")],
        )
        .add_params(pick)
        .properties(height=340)
    )
    st.altair_chart(alt.hconcat(scatter, bars), width="stretch")
    st.caption(
        "Bubble size = view-to-purchase conversion. Click a category to highlight"
    )

    st.markdown("#### Best selling items")
    items = pd.DataFrame(fetch("/stat/top-items", {**params, "limit": 50}))
    st.dataframe(
        items,
        hide_index=True,
        width="stretch",
        column_config={
            "item_id": st.column_config.TextColumn("Item"),
            "views": st.column_config.NumberColumn("Views", format="localized"),
            "carts": st.column_config.NumberColumn("Add to cart"),
            "purchases": st.column_config.ProgressColumn(
                "Purchases",
                format="%d",
                min_value=0,
                max_value=int(items["purchases"].max()) if len(items) else 1,
            ),
            "view_to_purchase": st.column_config.NumberColumn(
                "View -> purchase", format="percent"
            ),
        },
    )


def data_page(start, end, freq):
    df = dynamics(start, end, freq)
    st.dataframe(df, width="stretch", hide_index=True)
    st.download_button(
        "Download CSV",
        df.to_csv(index=False),
        f"dynamics_{start}_{end}_{freq}.csv",
        "text/csv",
    )


try:
    start, end, freq, window, compare = sidebar()
    st.markdown(
        f'<div class="hero"><h1>DataMetric</h1>'
        f"<p>Retail Rocket e-commerce · {start:%d %b %Y} – {end:%d %b %Y} · "
        f"by {freq}</p></div>",
        unsafe_allow_html=True,
    )

    pages = [
        st.Page(
            lambda: overview(start, end, freq, window, compare),
            title="Overview",
            icon=":material/dashboard:",
            url_path="overview",
            default=True,
        ),
        st.Page(
            lambda: funnel_page(start, end, freq, window),
            title="Funnel",
            icon=":material/filter_alt:",
            url_path="funnel",
        ),
        st.Page(
            lambda: audience_page(start, end, freq),
            title="Audience",
            icon=":material/groups:",
            url_path="audience",
        ),
        st.Page(
            lambda: products_page(start, end),
            title="Products",
            icon=":material/inventory_2:",
            url_path="products",
        ),
        st.Page(
            lambda: data_page(start, end, freq),
            title="Data",
            icon=":material/table:",
            url_path="data",
        ),
    ]
    st.navigation(pages, position="top").run()

except httpx.RequestError:
    st.error(
        f"Could not connect to the API at {API_URL}. Make sure the service is running"
    )
except httpx.HTTPStatusError as exc:
    st.error(f"API returned an error: {exc.response.status_code} {exc.response.text}")
