import logging
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from scripts.ch_loader import _sessionize
from scripts.config.logging import set_logging
from scripts.optimizers import SGD, AdaGrad, Adam, Momentum, RMSProp, step_decay
from scripts.purchase_model import MLP, build_dataset, train, train_val_split

set_logging()
logger = logging.getLogger(__name__)

CLEAN_DIR = Path("data/clean")
OUT_DIR = Path("reports/ml")
EPOCHS = 30
HIDDEN = 64


def md_table(df: pd.DataFrame) -> str:
    lines = ["| " + " | ".join(df.columns) + " |", "|" + "---|" * len(df.columns)]
    for row in df.itertuples(index=False):
        cells = [f"{v:.4f}" if isinstance(v, float) else str(v) for v in row]
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines)


def load_sessions() -> pd.DataFrame:
    path = CLEAN_DIR / "cart_sessions.parquet"
    if path.exists():
        return pd.read_parquet(path)
    df = _sessionize(pd.read_parquet(CLEAN_DIR / "events_clean.parquet"))
    sessions = build_dataset(df)
    sessions.to_parquet(path)
    return sessions


def regularization(x, y, x_val, y_val, columns):
    runs = [
        ("none", None, 0.0),
        ("l2", "l2", 1e-3),
        ("l2", "l2", 1e-2),
        ("l2", "l2", 5e-2),
        ("l1", "l1", 0.01),
        ("l1", "l1", 0.05),
        ("l1", "l1", 0.2),
    ]
    rows = []
    weights = {}
    curves = {}
    for name, reg, lam in runs:
        model = MLP(x.shape[1], HIDDEN, reg, lam)
        history = train(model, Adam(0.002), x, y, x_val, y_val, epochs=EPOCHS)
        w1 = model.params["W1"]
        feature_norm = np.abs(w1).sum(axis=1)
        last = history.iloc[-1]
        rows.append(
            {
                "reg": name,
                "lambda": lam,
                "train_loss": last["train_loss"],
                "val_loss": last["val_loss"],
                "best_val_loss": history["val_loss"].min(),
                "val_auc": last["val_auc"],
                "zero_weights": np.mean(w1 == 0),
                "features_off": int((feature_norm == 0).sum()),
            }
        )
        weights[f"{name} {lam:g}"] = w1.ravel()
        curves[f"{name} {lam:g}"] = history
        logger.info(
            "%s lambda=%g: val_loss=%.4f auc=%.4f",
            name,
            lam,
            last["val_loss"],
            last["val_auc"],
        )

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(13, 4.5))
    for key in ["none 0", "l2 0.01", "l1 0.05"]:
        h = curves[key]
        line = ax1.plot(h["epoch"], h["val_loss"], label=f"{key} val")[0]
        ax1.plot(h["epoch"], h["train_loss"], ls="--", color=line.get_color(), lw=1)
    ax1.set_title("Loss: train (dashed) vs validation")
    ax1.set_xlabel("epoch")
    ax1.legend()
    ax1.grid(alpha=0.3)

    bins = np.linspace(-1, 1, 81)
    for key in ["none 0", "l2 0.01", "l1 0.05"]:
        ax2.hist(weights[key], bins=bins, histtype="step", lw=1.5, label=key)
    ax2.set_yscale("log")
    ax2.set_title("First layer weights")
    ax2.legend()
    ax2.grid(alpha=0.3)
    fig.tight_layout()
    fig.savefig(OUT_DIR / "regularization.png", dpi=150)
    plt.close(fig)

    model = MLP(x.shape[1], HIDDEN, "l1", 0.2)
    train(model, Adam(0.002), x, y, x_val, y_val, epochs=EPOCHS)
    w1 = model.params["W1"]
    importance = pd.DataFrame(
        {
            "l1_norm": np.abs(w1).sum(axis=1),
            "nonzero_weights": (w1 != 0).sum(axis=1),
        },
        index=columns,
    ).sort_values("l1_norm", ascending=False)
    logger.info("l1: %.1f%% of first layer weights are zero", np.mean(w1 == 0) * 100)
    return pd.DataFrame(rows), importance


def optimizers(x, y, x_val, y_val):
    runs = {
        "SGD": (SGD(0.1), None),
        "SGD + step decay": (SGD(0.1), lambda lr0, e: step_decay(lr0, e, 0.5, 10)),
        "Momentum": (Momentum(0.05), None),
        "AdaGrad": (AdaGrad(0.05), None),
        "RMSProp": (RMSProp(0.002), None),
        "Adam": (Adam(0.002), None),
    }
    rows = []
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(13, 4.5))
    for name, (opt, schedule) in runs.items():
        model = MLP(x.shape[1], HIDDEN, seed=1)
        history = train(
            model, opt, x, y, x_val, y_val, epochs=EPOCHS, schedule=schedule
        )
        ax1.plot(history["epoch"], history["train_loss"], label=name)
        ax2.plot(history["epoch"], history["val_auc"], label=name)

        target = history["train_loss"].iloc[-1] * 1.02
        reached = history[history["train_loss"] <= target]["epoch"].min()
        rows.append(
            {
                "optimizer": name,
                "train_loss_ep1": history["train_loss"].iloc[0],
                "train_loss_ep5": history["train_loss"].iloc[4],
                "train_loss": history["train_loss"].iloc[-1],
                "val_loss": history["val_loss"].iloc[-1],
                "val_auc": history["val_auc"].iloc[-1],
                "epochs_to_2pct_of_final": int(reached),
            }
        )
        logger.info(
            "%s: train_loss=%.4f val_auc=%.4f",
            name,
            history["train_loss"].iloc[-1],
            history["val_auc"].iloc[-1],
        )

    ax1.set_title("Train loss")
    ax1.set_xlabel("epoch")
    ax1.set_yscale("log")
    ax2.set_title("Validation ROC AUC")
    ax2.set_xlabel("epoch")
    for ax in (ax1, ax2):
        ax.legend()
        ax.grid(alpha=0.3)
    fig.tight_layout()
    fig.savefig(OUT_DIR / "optimizers.png", dpi=150)
    plt.close(fig)
    return pd.DataFrame(rows)


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    sessions = load_sessions()
    x, y, x_val, y_val, columns = train_val_split(sessions)
    logger.info(
        "train %d, val %d, features %d, bought %.1f%%",
        len(x),
        len(x_val),
        x.shape[1],
        y.mean() * 100,
    )

    reg_table, importance = regularization(x, y, x_val, y_val, columns)
    opt_table = optimizers(x, y, x_val, y_val)

    text = (
        "# Purchase model: regularization and adaptive learning rate\n\n"
        f"Cart sessions: train {len(x):,} (before 2015-08-01), "
        f"validation {len(x_val):,}, features {x.shape[1]}, "
        f"MLP {x.shape[1]}-{HIDDEN}-1, {EPOCHS} epochs\n\n"
        "## L1 / L2\n\n"
        f"{md_table(reg_table)}\n\n"
        "Features after L1 (lambda=0.2), strongest and weakest:\n\n"
        f"{md_table(importance.head(8).reset_index(names='feature'))}\n\n"
        f"{md_table(importance.tail(8).reset_index(names='feature'))}\n\n"
        "![regularization](regularization.png)\n\n"
        "## Optimizers\n\n"
        f"{md_table(opt_table)}\n\n"
        "![optimizers](optimizers.png)\n"
    )
    (OUT_DIR / "report.md").write_text(text, encoding="utf-8")
    logger.info("saved report to %s", OUT_DIR)


if __name__ == "__main__":
    main()
