import logging
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from scripts.ch_loader import read_raw_events
from scripts.cleaning import (
    clean_events,
    report_to_markdown,
    upper_bound,
    visitor_features,
)
from scripts.config.logging import set_logging
from scripts.config.settings import settings

set_logging()
logger = logging.getLogger(__name__)

OUT_DIR = Path("data/clean")
REPORT_DIR = Path("reports/cleaning")


def methods_table(raw: pd.DataFrame) -> str:
    x = visitor_features(raw)["events_per_day"]
    lines = [
        "| Method | Threshold, events/day | Outlier visitors |",
        "|---|---:|---:|",
    ]
    for method in ["iqr", "iqr_log", "mad_log", "quantile"]:
        try:
            bound = upper_bound(x, method)
        except ValueError as exc:
            lines.append(f"| {method} | — | {exc} |")
            continue
        lines.append(f"| {method} | {bound:.1f} | {(x > bound).sum():,} |")
    return "\n".join(lines)


def plot_before_after(raw: pd.DataFrame, clean: pd.DataFrame) -> None:
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(14, 4.5))
    bins = np.logspace(0, 4, 50)

    for df, label in [(raw, "raw"), (clean, "clean")]:
        per_visitor = df.groupby("visitor_id").size()
        ax1.hist(per_visitor, bins=bins, histtype="step", lw=1.5, label=label)
        daily = df.set_index("timestamp").resample("D").size()
        ax2.plot(daily.index, daily.values, lw=1.2, label=label)

    ax1.set_xscale("log")
    ax1.set_yscale("log")
    ax1.set_title("Events per visitor")
    ax1.set_xlabel("events")
    ax1.set_ylabel("visitors")
    ax2.set_title("Events per day")
    ax2.set_ylabel("events")
    ax2.tick_params(axis="x", labelrotation=30)
    for ax in (ax1, ax2):
        ax.legend()
        ax.grid(alpha=0.3)

    fig.tight_layout()
    fig.savefig(REPORT_DIR / "before_after.png", dpi=150)
    plt.close(fig)


def plot_visitor_groups(flags: pd.DataFrame) -> None:
    regular = flags[~flags["is_bot"] & ~flags["is_wholesale"]]
    bots = flags[flags["is_bot"]]
    wholesale = flags[flags["is_wholesale"]]

    fig, ax = plt.subplots(figsize=(8, 4))
    ax.boxplot(
        [
            regular["events_per_day"],
            bots["events_per_day"],
            wholesale["events_per_day"],
        ],
        tick_labels=["regular", "bots", "wholesale"],
    )
    ax.set_yscale("log")
    ax.set_title("Events per day by visitor group")
    ax.set_ylabel("events/day")
    ax.grid(alpha=0.3)
    fig.tight_layout()
    fig.savefig(REPORT_DIR / "visitor_groups_boxplot.png", dpi=150)
    plt.close(fig)


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    REPORT_DIR.mkdir(parents=True, exist_ok=True)

    raw = read_raw_events(Path(settings.data_dir) / "events.csv")
    clean, flags, report = clean_events(raw)

    clean.to_parquet(OUT_DIR / "events_clean.parquet", index=False)
    flags.to_parquet(OUT_DIR / "visitor_flags.parquet")
    logger.info("saved clean data to %s", OUT_DIR)

    text = (
        "# events.csv cleaning\n\n"
        "## Removed rows\n\n"
        f"{report_to_markdown(report)}\n\n"
        "## Outlier methods on raw data\n\n"
        f"{methods_table(raw)}\n\n"
        "![before/after](before_after.png)\n\n"
        "![visitor groups](visitor_groups_boxplot.png)\n"
    )
    (REPORT_DIR / "report.md").write_text(text, encoding="utf-8")

    plot_before_after(raw, clean)
    plot_visitor_groups(flags)
    logger.info("saved report to %s", REPORT_DIR)


if __name__ == "__main__":
    main()
