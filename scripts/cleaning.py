import logging

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)

EVENT_TYPES = ["addtocart", "transaction", "view"]
REQUIRED_COLUMNS = [
    "visitor_id",
    "item_id",
    "event_type",
    "transaction_id",
    "timestamp",
]

BURST_SECONDS = 1
PARTIAL_DAY_RATIO = 0.5
BOT_QUANTILE = 0.999
BOT_MAX_CART_SHARE = 0.01
WHOLESALE_QUANTILE = 0.999


def check_schema(df: pd.DataFrame) -> pd.DataFrame:
    missing = [col for col in REQUIRED_COLUMNS if col not in df.columns]
    if missing:
        raise ValueError(f"missing columns: {missing}")

    is_tx = df["event_type"] == "transaction"
    ok = (
        df["visitor_id"].notna()
        & df["item_id"].notna()
        & df["timestamp"].notna()
        & df["event_type"].isin(EVENT_TYPES)
        & (is_tx == df["transaction_id"].notna())
    )
    return df[ok]


def drop_bursts(df: pd.DataFrame) -> pd.DataFrame:
    keys = ["visitor_id", "item_id", "event_type"]
    df = df.sort_values(keys + ["timestamp"])
    gap = df.groupby(keys)["timestamp"].diff()
    keep = (
        gap.isna()
        | (gap >= pd.Timedelta(seconds=BURST_SECONDS))
        | (df["event_type"] == "transaction")
    )
    return df[keep]


def trim_partial_days(df: pd.DataFrame) -> pd.DataFrame:
    day = df["timestamp"].dt.floor("D")
    per_day = day.value_counts().sort_index()
    full_days = per_day[per_day >= PARTIAL_DAY_RATIO * per_day.median()].index
    first, last = full_days.min(), full_days.max()
    logger.info("full days: %s .. %s", first.date(), last.date())
    return df[(day >= first) & (day <= last)]


def visitor_features(df: pd.DataFrame) -> pd.DataFrame:
    feats = (
        df.groupby(["visitor_id", "event_type"])
        .size()
        .unstack(fill_value=0)
        .reindex(columns=EVENT_TYPES, fill_value=0)
    )
    feats.columns.name = None
    feats["n_events"] = feats[EVENT_TYPES].sum(axis=1)
    feats["n_items"] = df.groupby("visitor_id")["item_id"].nunique()
    feats["active_days"] = (
        df.assign(day=df["timestamp"].dt.floor("D"))
        .groupby("visitor_id")["day"]
        .nunique()
    )
    feats["events_per_day"] = feats["n_events"] / feats["active_days"]
    feats["cart_share"] = feats["addtocart"] / feats["n_events"]
    return feats


def upper_bound(x: pd.Series, method: str) -> float:
    if method == "quantile":
        return x.quantile(BOT_QUANTILE)
    if method == "iqr":
        q1, q3 = x.quantile([0.25, 0.75])
        return q3 + 3 * (q3 - q1)

    lx = np.log1p(x)
    if method == "iqr_log":
        q1, q3 = lx.quantile([0.25, 0.75])
        return np.expm1(q3 + 3 * (q3 - q1))
    if method == "mad_log":
        mad = (lx - lx.median()).abs().median()
        if mad == 0:
            raise ValueError("MAD is 0")
        return np.expm1(lx.median() + 3.5 * mad / 0.6745)
    raise ValueError(f"unknown method: {method}")


def flag_visitors(feats: pd.DataFrame) -> pd.DataFrame:
    bot_bound = upper_bound(feats["events_per_day"], "quantile")
    buyers = feats[feats["transaction"] > 0]["transaction"]
    wholesale_bound = buyers.quantile(WHOLESALE_QUANTILE)
    logger.info(
        "bot > %.1f events/day, wholesale > %.0f purchases", bot_bound, wholesale_bound
    )

    feats = feats.copy()
    feats["is_bot"] = (
        (feats["events_per_day"] > bot_bound)
        & (feats["transaction"] == 0)
        & (feats["cart_share"] < BOT_MAX_CART_SHARE)
    )
    feats["is_wholesale"] = feats["transaction"] > wholesale_bound
    return feats


def share_without(df: pd.DataFrame, target: str, required: str) -> str:
    cols = ["visitor_id", "item_id"]
    target_pairs = df[df["event_type"] == target][cols].drop_duplicates()
    required_pairs = df[df["event_type"] == required][cols].drop_duplicates()
    merged = target_pairs.merge(required_pairs, how="left", indicator=True)
    missing = (merged["_merge"] == "left_only").sum()
    total = len(merged)
    if total == 0:
        return f"{target}: no events"
    return (
        f"{target} without {required} (same visitor-item): "
        f"{missing:,} of {total:,} ({missing / total:.1%})"
    )


def clean_events(df: pd.DataFrame):
    rows_before = len(df)
    steps = []

    before = len(df)
    df = check_schema(df)
    steps.append(
        ("schema", before - len(df), "nulls, unknown event, bad transaction_id")
    )

    before = len(df)
    df = df.drop_duplicates()
    steps.append(("duplicates", before - len(df), "identical rows"))

    before = len(df)
    df = drop_bursts(df)
    steps.append(
        ("bursts", before - len(df), f"same event on same item within {BURST_SECONDS}s")
    )

    before = len(df)
    df = trim_partial_days(df)
    first, last = df["timestamp"].min().date(), df["timestamp"].max().date()
    steps.append(("partial_days", before - len(df), f"kept {first} .. {last}"))

    flags = flag_visitors(visitor_features(df))
    bots = flags[flags["is_bot"]].index
    before = len(df)
    df = df[~df["visitor_id"].isin(bots)]
    steps.append(("bots", before - len(df), f"{len(bots):,} bot visitors"))

    for step, removed, reason in steps:
        logger.info("%s: -%d rows (%s)", step, removed, reason)

    wholesale = flags[flags["is_wholesale"]]
    notes = [
        f"wholesale: {len(wholesale):,} visitors, "
        f"{int(wholesale['transaction'].sum()):,} purchases",
        share_without(df, "transaction", "addtocart"),
        share_without(df, "transaction", "view"),
        share_without(df, "addtocart", "view"),
    ]

    report = {
        "rows_before": rows_before,
        "rows_after": len(df),
        "steps": steps,
        "notes": notes,
    }
    return df.sort_values("timestamp").reset_index(drop=True), flags, report


def report_to_markdown(report: dict) -> str:
    total = report["rows_before"]
    lines = ["| Step | Rows removed | Share | Reason |", "|---|---:|---:|---|"]
    for step, removed, reason in report["steps"]:
        lines.append(f"| {step} | {removed:,} | {removed / total:.3%} | {reason} |")

    removed = total - report["rows_after"]
    lines.append(
        f"| **Total** | **{removed:,}** | **{removed / total:.3%}** "
        f"| {total:,} -> {report['rows_after']:,} |"
    )
    lines += ["", "**Flagged, kept:**", ""]
    lines += [f"- {note}" for note in report["notes"]]
    return "\n".join(lines)
