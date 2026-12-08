import logging
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from scripts.ch_loader import _sessionize
from scripts.config.logging import set_logging
from scripts.config.settings import settings

set_logging()
logger = logging.getLogger(__name__)

CLEAN_DIR = Path("data/clean")
OUT_DIR = Path("reports/charts")

BLUE = "#2F5D8A"
GREY = "#9AA5B1"

plt.rcParams["figure.figsize"] = (11, 4.5)
plt.rcParams["axes.spines.top"] = False
plt.rcParams["axes.spines.right"] = False
plt.rcParams["axes.grid"] = True
plt.rcParams["grid.alpha"] = 0.3
plt.rcParams["axes.titleweight"] = "bold"


def save(fig, name: str) -> None:
    fig.tight_layout()
    fig.savefig(OUT_DIR / name, dpi=150)
    plt.close(fig)
    logger.info("saved %s", name)


def load_item_categories() -> pd.DataFrame:
    cache_path = CLEAN_DIR / "item_categories.parquet"
    if cache_path.exists():
        return pd.read_parquet(cache_path)

    data_dir = Path(settings.data_dir)
    chunks = []
    for name in ["item_properties_part1.csv", "item_properties_part2.csv"]:
        for chunk in pd.read_csv(data_dir / name, chunksize=2_000_000):
            chunks.append(chunk[chunk["property"] == "categoryid"])
    props = pd.concat(chunks).sort_values("timestamp")
    items = props.groupby("itemid")["value"].last().astype(int)

    tree = pd.read_csv(data_dir / "category_tree.csv").dropna()
    parents = dict(zip(tree["categoryid"], tree["parentid"].astype(int)))

    def find_root(category):
        seen = set()
        while category in parents and category not in seen:
            seen.add(category)
            category = parents[category]
        return category

    result = pd.DataFrame({"item_id": items.index, "category_id": items.values})
    result["root_id"] = result["category_id"].apply(find_root)
    result.to_parquet(cache_path, index=False)
    return result


def daily_visitors(df: pd.DataFrame) -> None:
    daily = df.groupby(df["timestamp"].dt.date)["visitor_id"].nunique()
    daily.index = pd.to_datetime(daily.index)

    fig, ax = plt.subplots()
    ax.plot(daily.index, daily, color=GREY, lw=1, label="daily")
    ax.plot(daily.index, daily.rolling(7).mean(), color=BLUE, lw=2, label="7-day MA")
    ax.set_title("Daily unique visitors")
    ax.set_ylabel("visitors")
    ax.legend()
    save(fig, "01_daily_visitors.png")


def funnel(df: pd.DataFrame) -> None:
    total = df["session_id"].nunique()
    views = df[df["event_type"] == "view"]["session_id"].nunique()
    carts = df[df["event_type"] == "addtocart"]["session_id"].nunique()
    purchases = df[df["event_type"] == "transaction"]["session_id"].nunique()

    labels = ["purchase", "add to cart", "view"]
    values = [purchases, carts, views]

    fig, ax = plt.subplots(figsize=(11, 3.5))
    bars = ax.barh(labels, values, color=BLUE)
    for bar, value in zip(bars, values):
        y = bar.get_y() + bar.get_height() / 2
        ax.text(value, y, f"  {value:,} ({value / total:.2%})", va="center")
    ax.set_xscale("log")
    ax.set_title(f"Session funnel ({total:,} sessions)")
    ax.grid(axis="y", visible=False)
    save(fig, "02_funnel.png")


def daily_conversion(df: pd.DataFrame) -> None:
    day = df["timestamp"].dt.floor("D")
    sessions = df.groupby(day)["session_id"].nunique()
    carts = df[df["event_type"] == "addtocart"].groupby(day)["session_id"].nunique()
    buys = df[df["event_type"] == "transaction"].groupby(day)["session_id"].nunique()
    purchase_rate = (buys / sessions * 100).fillna(0)
    cart_rate = (carts / sessions * 100).fillna(0)

    fig, ax = plt.subplots()
    ax.plot(purchase_rate.index, purchase_rate, color=GREY, lw=1)
    ax.plot(
        purchase_rate.index,
        purchase_rate.rolling(7).mean(),
        color=BLUE,
        lw=2,
        label="purchase",
    )
    ax.plot(
        cart_rate.index,
        cart_rate.rolling(7).mean(),
        color="#B08D57",
        lw=2,
        label="add to cart",
    )
    ax.set_title("Session conversion, % (7-day MA)")
    ax.set_ylabel("% of sessions")
    ax.legend()
    save(fig, "03_daily_conversion.png")


def weekly_sales(df: pd.DataFrame) -> None:
    days = df["timestamp"].dt.floor("D").drop_duplicates()
    days_in_week = days.groupby(days.dt.to_period("W").dt.start_time).size()
    full_weeks = days_in_week[days_in_week == 7].index

    tx = df[df["event_type"] == "transaction"]
    week = tx["timestamp"].dt.to_period("W").dt.start_time
    weekly = tx.groupby(week).agg(
        purchases=("item_id", "size"), orders=("transaction_id", "nunique")
    )
    weekly = weekly[weekly.index.isin(full_weeks)]

    fig, ax = plt.subplots()
    width = pd.Timedelta(days=2.8)
    ax.bar(weekly.index - width / 2, weekly["purchases"], width, color=BLUE)
    ax.bar(weekly.index + width / 2, weekly["orders"], width, color=GREY)
    ax.legend(["items purchased", "orders"])
    ax.set_title("Weekly sales (full weeks)")
    ax.set_ylabel("count")
    save(fig, "04_weekly_sales.png")


def weekday_hour(df: pd.DataFrame) -> None:
    grid = (
        df.groupby([df["timestamp"].dt.weekday, df["timestamp"].dt.hour])
        .size()
        .unstack(fill_value=0)
    )

    fig, ax = plt.subplots(figsize=(11, 3.8))
    image = ax.imshow(grid, aspect="auto", cmap="Blues")
    ax.set_title("Events by weekday and hour (UTC)")
    ax.set_yticks(range(7))
    ax.set_yticklabels(["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"])
    ax.set_xticks(range(0, 24, 2))
    ax.set_xlabel("hour")
    ax.grid(False)
    fig.colorbar(image, ax=ax, label="events")
    save(fig, "05_weekday_hour.png")


def sessions(df: pd.DataFrame) -> None:
    grouped = df.groupby("session_id")
    size = grouped.size()
    duration = grouped["timestamp"].max() - grouped["timestamp"].min()
    minutes = duration.dt.total_seconds() / 60

    fig, (ax1, ax2) = plt.subplots(1, 2)
    ax1.hist(size, bins=np.logspace(0, 3, 40), color=BLUE)
    ax1.set_xscale("log")
    ax1.set_yscale("log")
    ax1.set_title("Events per session")
    ax1.set_xlabel("events")
    ax2.hist(minutes[minutes > 0], bins=60, color=BLUE)
    ax2.set_yscale("log")
    ax2.set_title("Session duration (non-zero)")
    ax2.set_xlabel("minutes")
    save(fig, "06_sessions.png")


def top_categories(df: pd.DataFrame, categories: pd.DataFrame) -> None:
    tx = df[df["event_type"] == "transaction"].merge(categories, on="item_id")
    top = tx["root_id"].value_counts().head(10).sort_values()

    fig, ax = plt.subplots()
    ax.barh([f"root {c}" for c in top.index], top.values, color=BLUE)
    ax.set_title("Purchases by root category (top 10)")
    ax.set_xlabel("items purchased")
    ax.grid(axis="y", visible=False)
    save(fig, "07_categories.png")


def buyer_concentration(df: pd.DataFrame, flags: pd.DataFrame) -> None:
    per_buyer = df[df["event_type"] == "transaction"].groupby("visitor_id").size()
    per_buyer = per_buyer.sort_values(ascending=False)
    buyers_pct = np.arange(1, len(per_buyer) + 1) / len(per_buyer) * 100
    purchases_pct = per_buyer.cumsum() / per_buyer.sum() * 100

    wholesale = flags[flags["is_wholesale"]].index
    wholesale_share = per_buyer[per_buyer.index.isin(wholesale)].sum() / per_buyer.sum()

    fig, ax = plt.subplots()
    ax.plot(buyers_pct, purchases_pct, color=BLUE, lw=2)
    ax.plot([0, 100], [0, 100], color=GREY, ls="--", lw=1)
    ax.set_title(
        f"Purchase concentration: {len(wholesale)} wholesale buyers "
        f"= {wholesale_share:.1%} of purchases"
    )
    ax.set_xlabel("% of buyers (sorted by purchases)")
    ax.set_ylabel("% of purchases")
    save(fig, "08_buyer_concentration.png")


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    df = _sessionize(pd.read_parquet(CLEAN_DIR / "events_clean.parquet"))
    flags = pd.read_parquet(CLEAN_DIR / "visitor_flags.parquet")
    categories = load_item_categories()

    daily_visitors(df)
    funnel(df)
    daily_conversion(df)
    weekly_sales(df)
    weekday_hour(df)
    sessions(df)
    top_categories(df, categories)
    buyer_concentration(df, flags)


if __name__ == "__main__":
    main()
